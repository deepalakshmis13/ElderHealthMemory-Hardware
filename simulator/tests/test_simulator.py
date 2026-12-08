"""Simulator tests.

Unit tests: local queue persistence, atomic writes, schedule rules and time zones.
Integration test: starts the real FastAPI backend on port 8002 with its own throwaway
database (ehm_sim_test, dropped afterwards) and drives the simulator through pairing,
config sync, reminders, OK / LATER buttons, Wi-Fi loss, restart, reconnection,
duplicate protection and revocation.

Run from the project root:
    backend\\.venv\\Scripts\\python -m pytest simulator/tests -v
"""

import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "simulator"))

from ehm_sim.device import SimDevice  # noqa: E402
from ehm_sim.net import ApiError, Offline  # noqa: E402
from ehm_sim.schedule import doses_between, doses_for_day  # noqa: E402
from ehm_sim.storage import Storage  # noqa: E402

CONFIG = {
    "config_version": 3, "timezone": "Asia/Kolkata",
    "reminder": {"snooze_minutes": 10, "max_snoozes": 2, "repeat_every_min": 5, "max_repeats": 3},
    "schedules": [{
        "schedule_id": "a" * 24, "medication_id": "b" * 24, "medication_name": "Metformin", "dose_text": "1 tablet",
        "instructions": None, "times": ["08:00", "20:00"], "days_of_week": [0, 2, 4],
        "start_date": "2026-12-01", "end_date": "2026-12-31", "grace_minutes": 60,
    }],
}


# ================================================================ unit


def test_queue_survives_restart_and_removes_only_confirmed(tmp_path):
    s = Storage(tmp_path / "dev")
    for i in range(3):
        s.enqueue({"event_id": f"e-{i}", "type": "acknowledged", "dose_key": "k"})
    s2 = Storage(tmp_path / "dev")  # "power cycle"
    assert [e["event_id"] for e in s2.queue()] == ["e-0", "e-1", "e-2"]
    s2.remove_from_queue({"e-1"})
    assert [e["event_id"] for e in Storage(tmp_path / "dev").queue()] == ["e-0", "e-2"]


def test_torn_last_line_is_skipped(tmp_path):
    s = Storage(tmp_path / "dev")
    s.enqueue({"event_id": "ok-1"})
    with open(s.root / "queue/events.jsonl", "a", encoding="utf-8") as f:
        f.write('{"event_id": "half')  # power cut while writing
    assert [e["event_id"] for e in s.queue()] == ["ok-1"]


def test_identity_and_fired_state_persist(tmp_path):
    s = Storage(tmp_path / "dev")
    s.save_identity(device_uid="X", device_token="secret", device_id="abc")
    s.save_fired({"k": {"state": "acknowledged"}})
    s2 = Storage(tmp_path / "dev")
    assert s2.identity()["device_token"] == "secret" and s2.fired() == {"k": {"state": "acknowledged"}}
    s2.clear_credentials()
    assert "device_token" not in Storage(tmp_path / "dev").identity()


def test_schedule_rules_days_dates_and_timezone():
    mon = date(2026, 12, 7)  # Monday
    doses = doses_for_day(CONFIG, mon)
    assert [d.local_time for d in doses] == ["08:00", "20:00"]
    assert doses[0].dose_key == f"{'a' * 24}|2026-12-07|08:00"
    assert doses[0].at == datetime(2026, 12, 7, 2, 30, tzinfo=UTC)  # 08:00 IST
    assert doses_for_day(CONFIG, date(2026, 12, 8)) == []  # Tuesday not scheduled
    assert doses_for_day(CONFIG, date(2027, 1, 4)) == []  # after end date
    week = doses_between(CONFIG, datetime(2026, 12, 6, 18, 30, tzinfo=UTC), datetime(2026, 12, 13, 18, 30, tzinfo=UTC))
    assert len(week) == 6  # Mon, Wed, Fri x 2


def test_reminder_repeats_then_no_response(tmp_path):
    """Offline-only behaviour: no server needed."""
    now = [datetime(2026, 12, 7, 2, 30, tzinfo=UTC)]  # Monday 08:00 IST
    out = []
    dev = SimDevice("http://127.0.0.1:9", "UNIT-DEV-01", tmp_path, clock=lambda: now[0], say=out.append)
    dev.store.save_config(CONFIG)
    dev.set_wifi(False)
    dev.tick()
    assert dev.ringing and any("08:00 MEDICINE" in m for m in out)
    for _ in range(3):
        now[0] += timedelta(minutes=5)
        dev.tick()
    types = [e["type"] for e in dev.store.queue()]
    assert types == ["triggered", "no_response"]
    assert dev.ringing is None
    assert "taken" not in types


def test_ok_and_snooze_never_create_taken(tmp_path):
    now = [datetime(2026, 12, 7, 2, 30, tzinfo=UTC)]
    dev = SimDevice("http://127.0.0.1:9", "UNIT-DEV-02", tmp_path, clock=lambda: now[0], say=lambda m: None)
    dev.store.save_config(CONFIG)
    dev.set_wifi(False)
    dev.tick()
    assert "10 minutes" in dev.hold_later()
    now[0] += timedelta(minutes=10)
    dev.tick()  # rings again after the snooze
    assert dev.ringing
    assert "NOT mean the medicine was taken" in dev.press_ok()
    types = [e["type"] for e in dev.store.queue()]
    assert types == ["triggered", "snoozed", "triggered", "acknowledged"]
    # Restart: the same dose does not ring again
    dev2 = SimDevice("http://127.0.0.1:9", "UNIT-DEV-02", tmp_path, clock=lambda: now[0], say=lambda m: None)
    dev2.set_wifi(False)
    dev2.tick()
    assert dev2.ringing is None and len(dev2.store.queue()) == 4


def test_peripherals_follow_reminder_flow(tmp_path):
    """OLED, LED and I2S audio behave correctly through ring -> snooze -> ring -> OK."""
    now = [datetime(2026, 12, 7, 2, 30, tzinfo=UTC)]
    dev = SimDevice("http://127.0.0.1:9", "UNIT-DEV-04", tmp_path, clock=lambda: now[0], say=lambda m: None)
    dev.store.save_config(CONFIG)
    dev.set_wifi(False)
    assert dev.led.state == "offline" and "OFFLINE" in dev.display.render()
    dev.tick()
    assert dev.led.state == "reminder" and "08:00 MEDICINE" in dev.display.lines[0]
    assert dev.display.lines[1] == "Metformin"
    # Phase 5: chime, then a message (no family clip cached -> built-in fallback)
    assert dev.audio.log[-2:] == [("play", "chime"), ("play", "builtin:reminder")]
    # LATER short press while ringing does NOT snooze
    assert "Hold LATER" in dev.press("LATER", held_seconds=0.3)
    assert [e["type"] for e in dev.store.queue()] == ["triggered"]
    # LATER held = snooze
    assert "10 minutes" in dev.press("LATER", held_seconds=3)
    assert dev.led.state == "snoozed" and dev.audio.log[-2:] == [("stop", "builtin:reminder"), ("play", "snooze")]
    now[0] += timedelta(minutes=10)
    dev.tick()
    assert dev.led.state == "reminder"
    dev.press("OK")
    assert dev.display.lines[0] == "THANK YOU" and dev.audio.log[-1] == ("play", "confirm")
    dev.tick()
    assert dev.led.state == "offline"
    assert all(len(line) <= 20 for line in dev.display.lines)


def test_clock_not_set_pauses_reminders(tmp_path):
    now = [datetime(2026, 12, 7, 2, 30, tzinfo=UTC)]
    dev = SimDevice("http://127.0.0.1:9", "UNIT-DEV-05", tmp_path, clock=lambda: now[0], rtc_valid=False,
                    say=lambda m: None)
    dev.store.save_config(CONFIG)
    dev.set_wifi(False)
    dev.tick()
    assert dev.ringing is None and dev.store.queue() == []
    assert dev.display.lines[0] == "CLOCK NOT SET" and dev.led.state == "clock_error"
    assert dev.ring_next_due() is None
    dev.rtc.set_from_network(now[0])  # network time arrives
    dev.tick()
    assert dev.ringing and dev.store.queue()[0]["time_source"] == "ntp"


def test_rtc_time_source_after_reboot(tmp_path):
    now = [datetime(2026, 12, 7, 2, 30, tzinfo=UTC)]
    dev = SimDevice("http://127.0.0.1:9", "UNIT-DEV-06", tmp_path, clock=lambda: now[0], say=lambda m: None)
    dev.store.save_config(CONFIG)
    dev.set_wifi(False)
    dev.tick()
    assert dev.store.queue()[0]["time_source"] == "rtc"


def test_device_can_never_create_taken_or_skipped(tmp_path):
    dev = SimDevice("http://127.0.0.1:9", "UNIT-DEV-07", tmp_path, say=lambda m: None)
    for bad in ("taken", "skipped"):
        with pytest.raises(ValueError):
            dev._new_event("k", bad)
    assert dev.store.queue() == []


def test_queue_bound_drops_triggered_first(tmp_path, monkeypatch):
    from ehm_sim import storage as st

    monkeypatch.setattr(st, "MAX_QUEUE", 3)
    s = Storage(tmp_path / "dev")
    s.enqueue({"event_id": "a", "type": "acknowledged"})
    s.enqueue({"event_id": "t", "type": "triggered"})
    s.enqueue({"event_id": "b", "type": "snoozed"})
    s.enqueue({"event_id": "c", "type": "no_response"})
    assert [e["event_id"] for e in s.queue()] == ["a", "b", "c"]
    assert "dropped_queue_full" in (s.root / "queue/rejected.jsonl").read_text(encoding="utf-8")


def test_offline_sync_reports_offline(tmp_path):
    dev = SimDevice("http://127.0.0.1:9", "UNIT-DEV-03", tmp_path, say=lambda m: None)
    dev.store.save_identity(device_token="ehmd_x", device_id="d")
    dev.api.token = "ehmd_x"
    dev.set_wifi(False)
    assert "offline" in dev.sync()["error"]


# ================================================================ integration

PORT = 8002
BASE = f"http://127.0.0.1:{PORT}"
DB = "ehm_sim_test"


def _free(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def call(method, path, body=None, token=None):
    req = urllib.request.Request(BASE + "/api" + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, json.loads(raw) if raw else None


@pytest.fixture(scope="module")
def server():
    if not _free(PORT):
        pytest.skip(f"port {PORT} is busy")
    import tempfile

    storage_dir = tempfile.mkdtemp(prefix="ehm-sim-storage-")  # uploaded clips never land in backend/storage
    env = {**os.environ, "APP_ENV": "test", "MONGODB_DB": DB, "LOG_LEVEL": "WARNING",
           "JWT_SECRET": secrets.token_urlsafe(48), "DOSE_JOB_ENABLED": "false", "FIREBASE_ENABLED": "false",
           "PRIVATE_STORAGE_DIR": storage_dir}
    py = ROOT / "backend" / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        py = Path(sys.executable)
    proc = subprocess.Popen([str(py), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT)],
                            cwd=ROOT / "backend", env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                with urllib.request.urlopen(BASE + "/api/health", timeout=1) as r:
                    if r.status == 200:
                        break
            except OSError:
                time.sleep(0.5)
        else:
            pytest.fail("backend did not start")
        yield BASE
    finally:
        proc.terminate()
        proc.wait(timeout=20)
        import pymongo

        pymongo.MongoClient("mongodb://127.0.0.1:27017").drop_database(DB)
        import shutil

        shutil.rmtree(storage_dir, ignore_errors=True)


def _caretaker_with_schedule():
    email = f"sim-ct-{secrets.token_hex(3)}@example.com"
    s, b = call("POST", "/auth/register", {"name": "Sim Caretaker", "email": email, "password": "Str0ngPassw0rd",
                                          "account_type": "caretaker"})
    assert s == 201, b
    ct = b["access_token"]
    s, p = call("POST", "/patients", {"full_name": "Kamala Devi", "date_of_birth": "1948-03-03"}, ct)
    pid = p["id"]
    s, m = call("POST", f"/patients/{pid}/medications",
                {"name": "Amlodipine", "strength": "5 mg", "form": "tablet", "dose_amount": 1, "dose_unit": "tablet",
                 "route": "oral", "start_date": "2026-01-01"}, ct)
    local = datetime.now(ZoneInfo("Asia/Kolkata"))
    t1, t2 = (local + timedelta(minutes=3)).strftime("%H:%M"), (local + timedelta(minutes=8)).strftime("%H:%M")
    s, sch = call("POST", f"/patients/{pid}/schedules",
                  {"medication_id": m["id"], "times": sorted({t1, t2}), "days_of_week": list(range(7)),
                   "start_date": local.date().isoformat()}, ct)
    assert s == 201, sch
    return ct, pid


def _dose_status(ct, pid, key):
    local = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    s, d = call("GET", f"/patients/{pid}/doses?from={local - timedelta(days=1)}&to={local + timedelta(days=1)}", token=ct)
    return next(x["status"] for x in d["doses"] if x["dose_key"] == key)


def test_end_to_end_with_real_backend(server, tmp_path):
    ct, pid = _caretaker_with_schedule()
    out: list[str] = []
    dev = SimDevice(server, "SIM-IT-0001", tmp_path, poll_seconds=3600, say=out.append)

    # 1. Pairing: invalid code refused; the right code pairs; token stored, never printed
    code = dev.register()
    assert dev.poll_claim() is False  # waiting
    assert call("POST", f"/patients/{pid}/devices/pair", {"pairing_code": "000000" if code != "000000" else "111111"}, ct)[0] == 400
    s, out_dev = call("POST", f"/patients/{pid}/devices/pair", {"pairing_code": code, "label": "Simulator"}, ct)
    assert s == 201
    assert dev.poll_claim() is True and dev.paired
    token = dev.store.identity()["device_token"]
    assert not any(token in m for m in out)

    # 2. Config + heartbeat; caretaker sees it online and up to date
    rep = dev.sync()
    assert rep["error"] is None and rep["config"].startswith("updated") and rep["heartbeat"]
    s, devices = call("GET", "/devices", token=ct)
    assert devices[0]["connection"] == "online" and devices[0]["sync_status"] == "up_to_date"
    assert devices[0]["last_heartbeat"]["battery_pct"] == 92

    # 3. Ring + OK online -> acknowledged, never taken
    d1 = dev.ring_next_due()
    assert d1 is not None
    dev.press_ok()
    assert dev.sync()["confirmed"] == 2 and dev.store.queue() == []
    assert _dose_status(ct, pid, d1.dose_key) == "acknowledged"

    # 4. Wi-Fi off: snooze is stored locally; restart keeps the queue
    d2 = dev.ring_next_due()
    dev.set_wifi(False)
    assert "remind you again" in dev.hold_later()
    assert "offline" in dev.sync()["error"]
    assert [e["type"] for e in dev.store.queue()] == ["triggered", "snoozed"]
    queued = dev.store.queue()
    dev = SimDevice(server, "SIM-IT-0001", tmp_path, poll_seconds=3600, say=out.append)  # power cycle
    assert dev.paired and [e["event_id"] for e in dev.store.queue()] == [e["event_id"] for e in queued]

    # 5. Reconnect: queue uploaded, confirmed, deleted; snooze is not taken
    rep = dev.sync()
    assert rep["error"] is None and rep["confirmed"] == 2 and dev.store.queue() == []
    assert _dose_status(ct, pid, d2.dose_key) == "snoozed"

    # 6. Lost server response: the same events re-sent are duplicates, not new records
    res = dev.api.send_events([{k: v for k, v in e.items() if not k.startswith("_")} for e in queued])
    assert res["accepted"] == [] and sorted(res["duplicates"]) == sorted(e["event_id"] for e in queued)

    # 7. Caretaker answers the dose in the app; a delayed device event cannot overwrite it
    s, doses = call("GET", f"/patients/{pid}/doses?from={d2.local_date}&to={d2.local_date}", token=ct)
    dose_id = next(x["id"] for x in doses["doses"] if x["dose_key"] == d2.dose_key)
    assert call("POST", f"/patients/{pid}/doses/{dose_id}/events", {"type": "taken"}, ct)[0] == 201
    dev.store.enqueue({"event_id": "late-ack-0001", "dose_key": d2.dose_key, "type": "acknowledged",
                       "occurred_at": datetime.now(UTC).isoformat(), "config_version": 1, "time_source": "rtc"})
    assert dev.sync()["error"] is None
    assert _dose_status(ct, pid, d2.dose_key) == "taken"

    # 8. A device can never send "taken": rejected and kept in the local rejected log
    dev.store.enqueue({"event_id": "bad-taken-001", "dose_key": d2.dose_key, "type": "taken",
                       "occurred_at": datetime.now(UTC).isoformat()})
    dev.sync()
    assert dev.store.queue() == []
    rejected = (dev.store.root / "queue/rejected.jsonl").read_text(encoding="utf-8")
    assert "device_cannot_report_taken_or_skipped" in rejected

    # 9. Schedule changed by the caretaker -> device picks up the new config version
    old = dev.config()["config_version"]
    s, scheds = call("GET", f"/patients/{pid}/schedules", token=ct)
    call("PATCH", f"/patients/{pid}/schedules/{scheds[0]['id']}", {"times": ["06:45"]}, ct)
    rep = dev.sync()
    assert dev.config()["config_version"] > old and dev.config()["schedules"][0]["times"] == ["06:45"]

    # 10. Revocation: the next sync is refused and the device returns to pairing
    call("POST", f"/patients/{pid}/devices/{out_dev['id']}/revoke", {"reason": "test"}, ct)
    dev.store.enqueue({"event_id": "after-revoke-01", "dose_key": d2.dose_key, "type": "acknowledged",
                       "occurred_at": datetime.now(UTC).isoformat()})
    dev.sync()
    assert not dev.paired and any("revoked" in m for m in out)
    assert len(dev.store.queue()) == 1  # kept, not lost
    with pytest.raises(ApiError):
        dev.api.token = token
        dev.api.status()


def test_offline_device_shows_unknown_then_missed(server, tmp_path):
    """Server side of the offline rule, seen through the simulator: no false 'missed'."""
    import pymongo
    from bson import ObjectId

    ct, pid = _caretaker_with_schedule()
    dev = SimDevice(server, "SIM-IT-0002", tmp_path, poll_seconds=3600, say=lambda m: None)
    code = dev.register()
    call("POST", f"/patients/{pid}/devices/pair", {"pairing_code": code}, ct)
    dev.poll_claim()
    dev.set_wifi(False)  # never synced
    db = pymongo.MongoClient("mongodb://127.0.0.1:27017")[DB]
    local = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    s, d = call("GET", f"/patients/{pid}/doses?from={local}&to={local + timedelta(days=1)}", token=ct)
    first = d["doses"][0]
    db.dose_records.update_one({"_id": ObjectId(first["id"])},
                               {"$set": {"missed_after": datetime.now(UTC) - timedelta(minutes=1)}})
    s, d = call("GET", f"/patients/{pid}/doses?from={local}&to={local + timedelta(days=1)}", token=ct)
    mine = next(x for x in d["doses"] if x["id"] == first["id"])
    assert mine["status"] == "scheduled" and mine["awaiting_device"] is True
    dev.set_wifi(True)
    assert dev.sync()["error"] is None  # empty queue + heartbeat -> now it can be decided
    s, d = call("GET", f"/patients/{pid}/doses?from={local}&to={local + timedelta(days=1)}", token=ct)
    assert next(x for x in d["doses"] if x["id"] == first["id"])["status"] == "missed"


# ================================================================ Firebase emulator (optional)

def _emulators_up() -> bool:
    return not _free(9000) and not _free(9099)


@pytest.mark.skipif(not _emulators_up(), reason="Firebase emulators not running (cd firebase && npx firebase-tools emulators:start --only database,auth --project demo-ehm)")
def test_firebase_transport_against_emulator(tmp_path):
    """Backend (Admin SDK -> emulator) + simulator (custom token -> Auth emulator -> RTDB REST)."""
    port, db = 8003, "ehm_sim_fb_test"
    if not _free(port):
        pytest.skip(f"port {port} is busy")
    env = {**os.environ, "APP_ENV": "development", "MONGODB_DB": db, "LOG_LEVEL": "WARNING",
           "JWT_SECRET": secrets.token_urlsafe(48), "DOSE_JOB_ENABLED": "false",
           "FIREBASE_ENABLED": "true", "FIREBASE_PROJECT_ID": "demo-ehm",
           "FIREBASE_DATABASE_URL": "https://demo-ehm-default-rtdb.firebaseio.com",
           "FIREBASE_WEB_API_KEY": "fake-api-key", "FIREBASE_SYNC_INTERVAL_SECONDS": "1",
           "FIREBASE_DATABASE_EMULATOR_HOST": "127.0.0.1:9000", "FIREBASE_AUTH_EMULATOR_HOST": "127.0.0.1:9099"}
    env.pop("FIREBASE_CREDENTIALS_FILE", None)
    py = ROOT / "backend" / ".venv" / "Scripts" / "python.exe"
    proc = subprocess.Popen([str(py if py.exists() else sys.executable), "-m", "uvicorn", "app.main:app",
                             "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT / "backend", env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    global BASE
    old_base, BASE = BASE, f"http://127.0.0.1:{port}"
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(BASE + "/api/health", timeout=1)
                break
            except OSError:
                time.sleep(0.5)
        ct, pid = _caretaker_with_schedule()
        dev = SimDevice(BASE, "SIM-FB-0001", tmp_path, transport="firebase", auth_emulator="127.0.0.1:9099",
                        database_url="http://127.0.0.1:9000?ns=demo-ehm-default-rtdb", say=lambda m: None)
        code = dev.register()
        s, out_dev = call("POST", f"/patients/{pid}/devices/pair", {"pairing_code": code}, ct)
        assert s == 201 and dev.poll_claim()
        rep = dev.sync()
        assert rep["error"] is None and rep["config"].startswith("updated"), rep
        d = dev.ring_next_due()
        dev.press("OK")
        dev.sync()  # writes events to RTDB
        for _ in range(20):  # backend sync job (1 s) processes them and writes acks
            time.sleep(1)
            if dev.sync()["confirmed"] or not dev.store.queue():
                break
        assert dev.store.queue() == []
        assert _dose_status(ct, pid, d.dose_key) == "acknowledged"
        s, devices = call("GET", "/devices", token=ct)
        assert devices[0]["connection"] == "online"
        call("POST", f"/patients/{pid}/devices/{out_dev['id']}/revoke", {}, ct)
        dev.sync()
        assert not dev.paired
    finally:
        BASE = old_base
        proc.terminate()
        proc.wait(timeout=20)
        import pymongo

        pymongo.MongoClient("mongodb://127.0.0.1:27017").drop_database(db)


# ================================================================ Phase 5: family voice clips


def _wav(seconds=2.0, rate=16000, freq=440) -> bytes:
    import io
    import math
    import struct
    import wave

    n = int(seconds * rate)
    pcm = b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * freq * i / rate))) for i in range(n))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def test_voice_cache_verifies_hash_and_ids(tmp_path):
    import hashlib

    s = Storage(tmp_path / "dev")
    data = _wav(1.0)
    s.save_voice("abc123", data, hashlib.sha256(data).hexdigest())
    assert Storage(tmp_path / "dev").load_voice("abc123") == data  # survives restart
    s.voice_path("abc123").write_bytes(data[:-10])  # flash corruption
    assert s.load_voice("abc123") is None
    with pytest.raises(ValueError):
        s.voice_path("../identity")
    s.delete_voice("abc123")
    assert s.voice_index() == {} and not s.voice_path("abc123").exists()


def test_playback_priority_offline(tmp_path):
    import hashlib

    now = [datetime(2026, 12, 7, 2, 30, tzinfo=UTC)]
    dev = SimDevice("http://127.0.0.1:9", "UNIT-DEV-08", tmp_path, clock=lambda: now[0], say=lambda m: None)
    own, default = _wav(1.0, freq=300), _wav(1.5, freq=500)
    cfg = json.loads(json.dumps(CONFIG))
    cfg["schedules"][0]["voice_recording_id"] = "aaa111"
    cfg["default_recording_id"] = "bbb222"
    dev.store.save_config(cfg)
    dev.set_wifi(False)
    for rid, data in (("aaa111", own), ("bbb222", default)):
        dev.store.save_voice(rid, data, hashlib.sha256(data).hexdigest())
    d = dev.planned(24, 60)[0]
    assert dev._play_voice(d) == "voice:aaa111"  # schedule's own clip first
    dev.store.delete_voice("aaa111")
    assert dev._play_voice(d) == "voice:bbb222"  # then the default clip
    dev.store.delete_voice("bbb222")
    assert dev._play_voice(d) == "builtin:reminder"  # then the built-in message
    bad = _wav(1.0, rate=8000)  # wrong format is refused and removed
    dev.store.save_voice("aaa111", bad, hashlib.sha256(bad).hexdigest())
    assert dev._play_voice(d) == "builtin:reminder" and dev.store.voice_index() == {}


def _upload_voice(pid: str, token: str, data: bytes, title: str = "Amma, medicine time") -> tuple[int, dict]:
    boundary = "----ehm" + secrets.token_hex(8)
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"title\"\r\n\r\n{title}\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"m.wav\"\r\n"
        f"Content-Type: audio/wav\r\n\r\n"
    ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(BASE + f"/api/patients/{pid}/voice-recordings", data=body, method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def test_voice_clip_end_to_end_offline_playback(server, tmp_path):
    """Record (upload) -> assign -> device downloads + verifies -> Wi-Fi off -> reboot ->
    reminder plays the family clip from local storage -> clip deleted -> removed on next sync."""
    ct, pid = _caretaker_with_schedule()
    out: list[str] = []
    dev = SimDevice(server, "SIM-VOICE-0001", tmp_path, poll_seconds=3600, say=out.append)
    code = dev.register()
    assert call("POST", f"/patients/{pid}/devices/pair", {"pairing_code": code}, ct)[0] == 201
    assert dev.poll_claim() is True

    s, v = _upload_voice(pid, ct, _wav(2.0))
    assert s == 201 and v["status"] == "approved", v
    s, schedules = call("GET", f"/patients/{pid}/schedules", token=ct)
    sid = schedules[0]["id"]
    assert call("PUT", f"/patients/{pid}/schedules/{sid}/voice", {"recording_id": v["id"]}, ct)[0] == 200

    report = dev.sync()
    assert report["error"] is None and report.get("audio_downloaded") == [v["id"]], report
    assert dev.store.load_voice(v["id"]) is not None
    # The app now shows the clip as stored on the device (heartbeat cached_recording_ids)
    s, listed = call("GET", f"/patients/{pid}/voice-recordings", token=ct)
    assert listed[0]["on_device"] is True
    assert dev.sync().get("audio_downloaded") is None  # unchanged clips are not downloaded again

    # Wi-Fi off, power cycle, reminder time: the family voice plays from local storage
    dev.set_wifi(False)
    dev2 = SimDevice(server, "SIM-VOICE-0001", tmp_path, poll_seconds=3600, say=out.append)
    dev2.set_wifi(False)
    d = dev2.ring_next_due()
    assert d is not None and d.voice_recording_id == v["id"]
    assert dev2.audio.log[-2:] == [("play", "chime"), ("play", f"voice:{v['id']}")]

    # Caretaker deletes the clip; when Wi-Fi returns the device removes it
    req = urllib.request.Request(BASE + f"/api/patients/{pid}/voice-recordings/{v['id']}", method="DELETE")
    req.add_header("Authorization", f"Bearer {ct}")
    with urllib.request.urlopen(req, timeout=15) as r:
        assert r.status == 204
    dev2.set_wifi(True)
    report = dev2.sync()
    assert report.get("audio_removed") == [v["id"]] and dev2.store.voice_index() == {}
