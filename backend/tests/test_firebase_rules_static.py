"""Static consistency checks of firebase/database.rules.json against the backend code.

These do NOT evaluate the rules (only Firebase / the emulator can do that; see
test_firebase_emulator.py). They catch drift: a field the backend reads but the rules
reject, an event type the rules allow but the backend refuses, a device-writable path
without the ownership + registry check, and so on.
"""

import inspect
import json
import re
import sys
from pathlib import Path

from app.schemas.devices import DeviceEventIn, DeviceEventType, HeartbeatIn
from app.services import firebase_bridge

ROOT = Path(__file__).resolve().parents[2]
RULES = json.loads((ROOT / "firebase" / "database.rules.json").read_text(encoding="utf-8"))["rules"]
DEV = RULES["devices"]["$deviceId"]
OWNER = "auth != null && auth.uid === 'device_' + $deviceId && auth.token.device_id === $deviceId"
ACTIVE = "root.child('registry').child($deviceId).child('active').val() === true"


def test_default_deny_and_registry_closed():
    assert RULES[".read"] is False and RULES[".write"] is False
    assert RULES["registry"] == {".read": False, ".write": False}
    assert set(RULES) == {".read", ".write", "registry", "devices"}
    assert ".read" not in RULES["devices"] and ".write" not in RULES["devices"]


def test_device_read_requires_own_uid_and_active_registry():
    assert DEV[".read"] == f"{OWNER} && {ACTIVE}"
    assert ".write" not in DEV  # no blanket write on the subtree


def test_backend_owned_paths_are_read_only_for_devices():
    for path in ("config", "doses", "commands", "event_acks"):
        assert DEV[path] == {".write": False}, path


def test_every_device_write_checks_owner_and_registry():
    writes = [DEV["status"][".write"], DEV["events"]["$eventId"][".write"], DEV["command_acks"]["$cmdId"][".write"]]
    for w in writes:
        assert w.startswith(f"{OWNER} && {ACTIVE}")
    assert "!data.exists()" in DEV["events"]["$eventId"][".write"]  # create-only
    assert "!data.exists()" in DEV["command_acks"]["$cmdId"][".write"]


def test_event_rules_match_backend_schema():
    ev = DEV["events"]["$eventId"]
    fields = {k for k in ev if not k.startswith((".", "$"))}
    assert fields <= set(DeviceEventIn.model_fields)
    assert ev["$other"] == {".validate": False}
    allowed = re.search(r"\^\((.*)\)\$", ev["type"][".validate"]).group(1).split("|")
    assert sorted(allowed) == sorted(t.value for t in DeviceEventType)
    assert "taken" not in allowed and "skipped" not in allowed
    assert "ntp|rtc" in ev["time_source"][".validate"]


def test_status_rules_match_heartbeat_schema():
    st = DEV["status"]
    fields = {k for k in st if not k.startswith((".", "$"))}
    # cached_recording_ids is Phase 5 and HTTPS-only; everything else must line up exactly
    assert fields - {"last_seen"} == set(HeartbeatIn.model_fields) - {"cached_recording_ids"}
    assert "newData.val() === now" in st["last_seen"][".validate"]  # server timestamp only


def test_bridge_uses_only_documented_paths():
    src = inspect.getsource(firebase_bridge)
    used = set(re.findall(r'f"devices/\{device\.id\}/([a-z_]+)', src))
    assert used == {"config", "doses", "commands", "command_acks", "status", "events", "event_acks"}
    assert set(DEV) - {".read"} == used
    assert 'f"registry/{device.id}"' in src


def test_simulator_event_ids_satisfy_rules():
    sys.path.insert(0, str(ROOT / "simulator"))
    from ehm_sim.device import SimDevice

    key_re = re.search(r"\$eventId\.matches\(/(.*?)/\)", DEV["events"]["$eventId"][".validate"]).group(1)
    for uid in ("SIM-ESP32-0001", "esp32:AA:BB:CC:DD", "dev.with.dots_1"):
        dev = SimDevice.__new__(SimDevice)
        dev.uid = uid
        eid = f"{uid[-8:].replace('.', '-').replace(':', '-')}-0123456789abcdef"
        assert re.fullmatch(key_re, eid), eid


def test_no_service_account_material_in_rules_or_emulator_config():
    for f in ("database.rules.json", "firebase.json"):
        text = (ROOT / "firebase" / f).read_text(encoding="utf-8")
        assert "private_key" not in text and "client_email" not in text and "projectId" not in text


def test_backend_refuses_credentials_inside_project(tmp_path):
    import pytest

    from app.services.realtime import PROJECT_ROOT, RealtimeError, check_credentials_location

    assert (PROJECT_ROOT / "backend").is_dir() and (PROJECT_ROOT / "frontend").is_dir()
    for inside in (PROJECT_ROOT / "backend" / "sa.json", PROJECT_ROOT / "firebase" / "key.json"):
        with pytest.raises(RealtimeError):
            check_credentials_location(str(inside))
    check_credentials_location(str(tmp_path / "outside.json"))  # outside the project: allowed
