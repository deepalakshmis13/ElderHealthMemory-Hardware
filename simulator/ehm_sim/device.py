"""The simulated ESP32-S3 reminder device (all behaviour, no terminal UI).

Follows the device contract in docs/HARDWARE_INTEGRATION_GUIDE.md:
- pairing: register -> show 6-digit code -> poll claim -> store device token;
- reminders come from the schedule RULES in the last good config (works offline);
- OK short press while ringing = "acknowledged" (NEVER "taken");
  LATER long press (hold) while ringing = "snoozed" (NEVER "taken");
  LATER short press = show status; OK short press when idle = show next medicine;
- unanswered reminders repeat every `repeat_every_min`, up to `max_repeats`, then "no_response";
- every event is written to local persistent storage FIRST, then uploaded; a queued event
  is deleted only after the server confirms it (accepted / duplicate / rejected);
- no reminders and no events while the clock is not valid;
- reconnect order: clock -> upload queue -> config -> answered doses -> heartbeat.
"""

import threading
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from .hardware import Audio, Buttons, Display, Led, Rtc, host_now
from .net import ApiError, DeviceApi, FirebaseRtdb, Offline, Wifi
from .schedule import PlannedDose, doses_between
from .storage import Storage

FINAL_STATES = {"acknowledged", "no_response", "answered_in_app"}
DEVICE_EVENT_TYPES = ("triggered", "acknowledged", "snoozed", "no_response")  # the device can send nothing else
CLOCK_RESYNC = timedelta(hours=6)


class SimDevice:
    def __init__(
        self,
        server: str,
        device_uid: str,
        state_dir: str | Path,
        *,
        transport: str = "https",
        firmware: str = "sim-1.0",
        auth_emulator: str | None = None,
        database_url: str | None = None,
        poll_seconds: int = 60,
        heartbeat_seconds: int = 300,
        clock: Callable[[], datetime] = host_now,
        rtc_valid: bool = True,
        storage_capacity_kb: int | None = None,
        say: Callable[[str], None] = print,
    ) -> None:
        if transport not in ("https", "firebase"):
            raise ValueError("transport must be https or firebase")
        self.uid = device_uid
        self.transport = transport
        self.firmware = firmware
        self.say = say
        self.wifi = Wifi()
        self.api = DeviceApi(server, self.wifi)
        self.fb = FirebaseRtdb(self.api, self.wifi, auth_emulator, database_url) if transport == "firebase" else None
        self.store = Storage(Path(state_dir) / device_uid)
        self.poll_seconds, self.heartbeat_seconds = poll_seconds, heartbeat_seconds
        self.storage_capacity_kb = storage_capacity_kb
        self.lock = threading.RLock()

        # Peripherals (behaviour only; no pins or part numbers)
        self.rtc = Rtc(clock, valid=rtc_valid)
        self.display = Display(echo=say)
        self.led = Led()
        self.audio = Audio(echo=say)
        self.buttons = Buttons()

        ident = self.store.identity()
        self.store.save_identity(device_uid=device_uid)
        self.api.token = ident.get("device_token")
        self.device_id: str | None = ident.get("device_id")
        self.claim_secret: str | None = None  # RAM only, like the firmware
        self.pairing_code: str | None = None
        self.ringing: str | None = None
        self.last_sync: datetime | None = None
        self.last_heartbeat: datetime | None = None
        self.last_server: dict = {}
        self.last_error: str | None = None
        self.battery_pct = 92
        self._was_online = True
        self._identify_until: datetime | None = None
        self.refresh_idle()

    # ================================================================ helpers
    def clock(self) -> datetime:
        return self.rtc.now()

    @property
    def paired(self) -> bool:
        return bool(self.api.token)

    def config(self) -> dict | None:
        return self.store.config()

    def online(self) -> bool:
        return self.wifi.connected and self.last_error is None

    def refresh_idle(self) -> None:
        """Idle screen + LED when no reminder is ringing."""
        if self.ringing:
            return
        if self.pairing_code:
            self.led.set("pairing")
            return
        if not self.rtc.valid:
            self.display.show("CLOCK NOT SET", "Connect to Wi-Fi", "Reminders paused")
            self.led.set("clock_error")
            return
        cfg = self.config()
        now = self.clock()
        tz_now = now
        if cfg:
            from zoneinfo import ZoneInfo
            tz_now = now.astimezone(ZoneInfo(cfg["timezone"]))
        nxt = next(iter(self.planned(hours=24)), None) if cfg else None
        net = "Wi-Fi OK" if self.wifi.connected else "OFFLINE"
        q = len(self.store.queue())
        self.display.show(
            tz_now.strftime("%H:%M  %a %d %b"),
            f"Next {nxt.local_time} {nxt.medication_name}" if nxt else ("No medicine today" if cfg else "Waiting for setup"),
            f"{net}  Q:{q}",
        )
        fired = self.store.fired()
        if self._identify_until and now < self._identify_until:
            self.led.set("identify")
        elif any(e.get("state") == "snoozed" for e in fired.values()):
            self.led.set("snoozed")
        elif not self.wifi.connected:
            self.led.set("offline")
        else:
            self.led.set("ok")

    # ================================================================ pairing
    def register(self) -> str:
        reg = self.api.register(self.uid, self.firmware)
        self.claim_secret, self.pairing_code = reg["claim_secret"], reg["pairing_code"]
        code = reg["pairing_code"]
        self.display.show("PAIRING CODE", f"   {code[:3]} {code[3:]}", "Enter it in the app", "Valid 10 minutes")
        self.led.set("pairing")
        return code

    def poll_claim(self) -> bool:
        """True once paired (token stored). Raises ApiError 410 when the code expired."""
        if not self.claim_secret:
            raise RuntimeError("register() first")
        status, body = self.api.claim(self.uid, self.claim_secret)
        if status == 202:
            return False
        self.api.token = body["device_token"]
        self.device_id = body["device_id"]
        self.store.save_identity(device_token=body["device_token"], device_id=body["device_id"])
        self.claim_secret = self.pairing_code = None
        name = body.get("patient_first_name") or "patient"
        self.display.show("PAIRED", f"Hello {name}")
        self.audio.play("confirm")
        self.say(f"Paired with {name}'s account.")
        self.refresh_idle()
        return True

    def forget_pairing(self) -> None:
        with self.lock:
            self.api.token = None
            self.device_id = None
            self.store.clear_credentials()
            if self.fb:
                self.fb.id_token = None

    def _handle_auth_error(self, e: ApiError) -> bool:
        if e.status == 401 and e.code == "invalid_device_token":
            self.say("!! The server says this device is not paired any more (revoked). "
                     "Pair it again to continue. Queued events are kept.")
            self.forget_pairing()
            self.display.show("NOT PAIRED", "Ask your caretaker", "to pair this device")
            return True
        return False

    # ================================================================ events
    def _new_event(self, dose_key: str, etype: str) -> dict:
        if etype not in DEVICE_EVENT_TYPES:
            raise ValueError(f"a device never reports {etype!r}")  # never taken / skipped
        if not self.rtc.valid:
            raise RuntimeError("clock not valid: events need a real timestamp")
        cfg = self.config() or {}
        ev = {
            "event_id": f"{self.uid[-8:].replace('.', '-').replace(':', '-')}-{uuid.uuid4().hex[:16]}",
            "dose_key": dose_key,
            "type": etype,
            "occurred_at": self.clock().isoformat(timespec="seconds"),
            "config_version": cfg.get("config_version", 0),
            "time_source": self.rtc.source or "rtc",
        }
        self.store.enqueue(ev)  # persisted first: survives power loss and Wi-Fi drops
        return ev

    # ================================================================ reminders
    def planned(self, hours: int = 24, back_minutes: int = 0) -> list[PlannedDose]:
        cfg = self.config()
        if not cfg:
            return []
        now = self.clock()
        return doses_between(cfg, now - timedelta(minutes=back_minutes), now + timedelta(hours=hours))

    def _dose(self, key: str) -> PlannedDose | None:
        return next((d for d in self.planned(48, 24 * 60) if d.dose_key == key), None)

    def _announce(self, d: PlannedDose, repeat: int = 0) -> None:
        self.display.show(f"{d.local_time} MEDICINE", d.medication_name, d.dose_text,
                          "OK=seen  hold LATER", echo=True)
        if d.instructions:
            self.say(f"  ({d.instructions})")
        if repeat:
            self.say(f"  (repeat {repeat})")
        self.led.set("reminder")
        self.audio.play("chime")
        self._play_voice(d)

    def _play_voice(self, d: PlannedDose) -> str:
        """Playback priority: the schedule's clip -> the patient's default clip -> built-in
        message. Clips are read from local storage, so this works with Wi-Fi off."""
        cfg = self.config() or {}
        for rid in (d.voice_recording_id, cfg.get("default_recording_id")):
            data = self.store.load_voice(rid) if rid else None
            if data is not None:
                try:
                    self.audio.play_wav(f"voice:{rid}", data)
                    return f"voice:{rid}"
                except ValueError as e:  # corrupt / wrong format: drop it, it is fetched again later
                    self.say(f"  (clip {rid} unusable: {e})")
                    self.store.delete_voice(rid)
        self.audio.play("builtin:reminder")
        return "builtin:reminder"

    def sync_audio(self, report: dict) -> None:
        """Make local clips match the config's audio_manifest: download missing/changed clips
        (HTTPS, device token), verify size + SHA-256 before keeping them, delete unlisted ones."""
        import hashlib

        manifest = {e["recording_id"]: e for e in (self.config() or {}).get("audio_manifest", [])}
        have = self.store.voice_index()
        for rid in set(have) - set(manifest):
            self.store.delete_voice(rid)
            report.setdefault("audio_removed", []).append(rid)
        for rid, e in manifest.items():
            if self.store.load_voice(rid) is not None and have.get(rid) == e["sha256"]:
                continue
            if self.storage_capacity_kb is not None:
                used = sum(p.stat().st_size for p in self.store.root.rglob("*") if p.is_file())
                if used + e["size_bytes"] > self.storage_capacity_kb * 1024:
                    report.setdefault("audio_errors", []).append(f"{rid}: not enough storage")
                    continue
            data, header_sha = self.api.download_audio(e["path"])
            sha = hashlib.sha256(data).hexdigest()
            if len(data) != e["size_bytes"] or sha != e["sha256"] or (header_sha and header_sha != sha):
                report.setdefault("audio_errors", []).append(f"{rid}: size/hash mismatch, not kept")
                continue
            self.store.save_voice(rid, data, sha)
            report.setdefault("audio_downloaded", []).append(rid)

    def _repeat(self) -> timedelta:
        return timedelta(minutes=(self.config() or {}).get("reminder", {}).get("repeat_every_min", 5))

    def ring(self, d: PlannedDose) -> None:
        with self.lock:
            fired = self.store.fired()
            entry = fired.get(d.dose_key, {"snoozes": 0})
            entry.update(state="ringing", rings=1, next_at=(self.clock() + self._repeat()).isoformat())
            fired[d.dose_key] = entry
            self.store.save_fired(fired)
            self.ringing = d.dose_key
            self._new_event(d.dose_key, "triggered")
            self._announce(d)

    def ring_next_due(self) -> PlannedDose | None:
        """Demo helper: ring the closest dose due within the next 60 minutes or the grace window."""
        with self.lock:
            if not self.rtc.valid:
                return None
            fired, answered = self.store.fired(), self.store.answered()
            for d in self.planned(hours=1, back_minutes=60):
                if fired.get(d.dose_key, {}).get("state") not in FINAL_STATES and d.dose_key not in answered:
                    self.ring(d)
                    return d
            return None

    # ---------------------------------------------------------------- buttons
    def press(self, button: str, held_seconds: float = 0.2) -> str:
        kind = self.buttons.classify(held_seconds)
        if button == Buttons.OK:
            return self.press_ok()
        if button == Buttons.LATER:
            return self.hold_later() if kind == "long" else self.later_short()
        raise ValueError(button)

    def press_ok(self) -> str:
        with self.lock:
            if not self.ringing:
                nxt = next(iter(self.planned()), None)
                text = f"Next: {nxt.local_time} {nxt.medication_name}" if nxt else "No medicine scheduled."
                self.display.show("NEXT MEDICINE", text[6:] if nxt else text)
                return text
            key, self.ringing = self.ringing, None
            fired = self.store.fired()
            fired[key]["state"] = "acknowledged"
            self.store.save_fired(fired)
            self._new_event(key, "acknowledged")
            self.audio.stop()
            self.audio.play("confirm")
            self.display.show("THANK YOU", "Reminder seen")
            self.led.set("ok")
            return "Thank you. (Recorded as 'reminder acknowledged' - this does NOT mean the medicine was taken.)"

    def later_short(self) -> str:
        with self.lock:
            if self.ringing:
                return "Hold LATER to snooze, or press OK when you have seen the reminder."
            q = len(self.store.queue())
            sync = self.last_sync.strftime("%H:%M") if self.last_sync else "never"
            self.display.show("STATUS", f"Wi-Fi {'ON' if self.wifi.connected else 'OFF'}  Q:{q}",
                              f"Battery {self.battery_pct}%", f"Synced {sync}")
            return f"Wi-Fi {'ON' if self.wifi.connected else 'OFF'}, battery {self.battery_pct}%, " \
                   f"{q} event(s) waiting, last sync {sync}"

    def hold_later(self) -> str:
        with self.lock:
            if not self.ringing:
                return self.later_short()
            cfg = (self.config() or {}).get("reminder", {})
            fired = self.store.fired()
            entry = fired[self.ringing]
            if entry.get("snoozes", 0) >= cfg.get("max_snoozes", 2):
                self.display.show("NO MORE SNOOZES", "Press OK when seen")
                return "No more snoozes for this dose. Press OK when you have seen the reminder."
            minutes = cfg.get("snooze_minutes", 10)
            entry.update(state="snoozed", snoozes=entry.get("snoozes", 0) + 1,
                         next_at=(self.clock() + timedelta(minutes=minutes)).isoformat())
            self.store.save_fired(fired)
            self._new_event(self.ringing, "snoozed")
            self.ringing = None
            self.audio.stop()
            self.audio.play("snooze")
            self.display.show("SNOOZED", f"Again in {minutes} min")
            self.led.set("snoozed")
            return f"OK, I will remind you again in {minutes} minutes."

    # ---------------------------------------------------------------- main loop
    def tick(self) -> None:
        """Call about once a second: fires reminders, repeats, snoozes and periodic sync."""
        with self.lock:
            if self.rtc.valid:
                self._reminders()
            online_now = self.wifi.connected
            reconnected = online_now and not self._was_online
            self._was_online = online_now
            now = self.clock()
            if self.paired and online_now and (
                reconnected or self.last_sync is None or not self.rtc.valid
                or now - self.last_sync >= timedelta(seconds=self.poll_seconds)
            ):
                if reconnected:
                    self.say("(Wi-Fi back: syncing stored events)")
                self.sync()
            self.refresh_idle()

    def _reminders(self) -> None:
        now = self.clock()
        cfg = self.config()
        if not cfg:
            return
        max_repeats = cfg.get("reminder", {}).get("max_repeats", 3)
        fired, answered = self.store.fired(), self.store.answered()
        changed = False
        for d in doses_between(cfg, now - timedelta(minutes=60), now + timedelta(seconds=1)):
            if d.dose_key not in fired and now <= d.at + timedelta(minutes=d.grace_minutes):
                if d.dose_key in answered:
                    fired[d.dose_key] = {"state": "answered_in_app"}
                    changed = True
                elif not self.ringing:
                    self.store.save_fired(fired)
                    self.ring(d)
                    fired = self.store.fired()
        for key, e in list(fired.items()):
            due = e.get("next_at") and now >= datetime.fromisoformat(e["next_at"])
            if e.get("state") == "ringing" and due:
                if e["rings"] < max_repeats:
                    e["rings"] += 1
                    e["next_at"] = (now + self._repeat()).isoformat()
                    d = self._dose(key)
                    if d:
                        self._announce(d, e["rings"] - 1)
                else:
                    e["state"] = "no_response"
                    self._new_event(key, "no_response")
                    if self.ringing == key:
                        self.ringing = None
                        self.audio.stop()
                    self.say(f"(No button pressed for {key.split('|')[2]}: recorded 'no response'.)")
                changed = True
            elif e.get("state") == "snoozed" and due and not self.ringing:
                e.update(state="ringing", rings=1, next_at=(now + self._repeat()).isoformat())
                self.ringing = key
                self._new_event(key, "triggered")
                d = self._dose(key)
                if d:
                    self._announce(d)
                changed = True
        if changed:
            self.store.save_fired(fired)

    # ================================================================ sync
    def sync(self) -> dict:
        """Reconnect order: clock -> upload queue -> config -> answered doses -> heartbeat."""
        report = {"uploaded": 0, "confirmed": 0, "config": "unchanged", "heartbeat": False, "error": None}
        with self.lock:
            if not self.paired:
                report["error"] = "not paired"
                return report
            try:
                self._sync_clock(report)
                if self.transport == "https":
                    self._upload_https(report)
                    new = self.api.config((self.config() or {}).get("config_version"))
                    if new is not None:
                        self.store.save_config(new)
                        report["config"] = f"updated to v{new['config_version']}"
                    self.store.save_answered({d["dose_key"] for d in self.api.upcoming()
                                              if d["status"] not in ("scheduled", "triggered", "snoozed")})
                else:
                    self._upload_firebase(report)
                    cfg = self.fb.get("config")  # type: ignore[union-attr]
                    if cfg and cfg.get("config_version") != (self.config() or {}).get("config_version"):
                        self.store.save_config(cfg)
                        report["config"] = f"updated to v{cfg['config_version']}"
                    doses = self.fb.get("doses") or {}  # type: ignore[union-attr]
                    self.store.save_answered({d["dose_key"] for d in doses.values() if d.get("answered")})
                    self._run_commands(report)
                # Clips always come over HTTPS (Firebase carries only the manifest).
                self.sync_audio(report)
                now = self.clock()
                if report["uploaded"] or report["config"] != "unchanged" or report.get("audio_downloaded") or \
                        report.get("audio_removed") or self.last_heartbeat is None or \
                        now - self.last_heartbeat >= timedelta(seconds=self.heartbeat_seconds):
                    self.send_heartbeat()
                    report["heartbeat"] = True
                self.last_sync = now
                self.last_error = None
            except Offline as e:
                report["error"] = self.last_error = f"offline ({e})"
            except ApiError as e:
                if not self._handle_auth_error(e):
                    report["error"] = self.last_error = str(e)
        return report

    def _sync_clock(self, report: dict) -> None:
        """Real firmware uses SNTP. The simulator uses the backend's server_time instead."""
        if self.rtc.valid and self.rtc.source == "ntp" and self.rtc.last_network_sync and \
                self.clock() - self.rtc.last_network_sync < CLOCK_RESYNC:
            return
        st = self.api.status()
        self.rtc.set_from_network(datetime.fromisoformat(st["server_time"].replace("Z", "+00:00")))
        report["clock"] = "set from network time"

    def send_heartbeat(self) -> None:
        cfg = self.config() or {}
        body = {"queue_len": len(self.store.queue()), "battery_pct": self.battery_pct, "wifi_rssi": -61,
                "time_valid": self.rtc.valid, "config_version": cfg.get("config_version", 0),
                "firmware_version": self.firmware, "cached_recording_ids": sorted(self.store.voice_index())}
        if self.storage_capacity_kb is not None:
            used_kb = sum(p.stat().st_size for p in self.store.root.rglob("*") if p.is_file()) // 1024
            body["storage_free_kb"] = max(0, self.storage_capacity_kb - used_kb)
        if self.transport == "https":
            self.last_server = self.api.heartbeat(body)
        else:
            status = self.fb.put("status", {**body, "last_seen": {".sv": "timestamp"}})  # type: ignore[union-attr]
            if status != 200:
                raise ApiError(status, "firebase_status_rejected", "status write rejected")
        self.last_heartbeat = self.clock()

    def _confirm(self, results: dict[str, tuple[str, str | None]], report: dict) -> None:
        queue = {e["event_id"]: e for e in self.store.queue()}
        for eid, (result, reason) in results.items():
            if result == "rejected" and eid in queue:
                self.store.log_rejected(queue[eid], reason or "rejected")
                self.say(f"(Server rejected event {eid}: {reason})")
        self.store.remove_from_queue(set(results))
        report["confirmed"] += len(results)

    def _upload_https(self, report: dict) -> None:
        while True:
            batch = [{k: v for k, v in e.items() if not k.startswith("_")} for e in self.store.queue()[:50]]
            if not batch:
                return
            res = self.api.send_events(batch)  # if this times out, the same ids are re-sent next time
            results = {eid: ("accepted", None) for eid in res["accepted"]}
            results.update({eid: ("duplicate", None) for eid in res["duplicates"]})
            results.update({r["event_id"]: ("rejected", r["reason"]) for r in res["rejected"]})
            report["uploaded"] += len(batch)
            self._confirm(results, report)
            if not results:  # pragma: no cover - server answered nothing: avoid a busy loop
                return

    def _upload_firebase(self, report: dict) -> None:
        sent = set()
        for e in self.store.queue():
            if e.get("_sent"):
                continue
            body = {k: v for k, v in e.items() if not k.startswith("_")}
            status = self.fb.put(f"events/{e['event_id']}", body)  # type: ignore[union-attr]
            if status == 200 or self.fb.get(f"events/{e['event_id']}") is not None:  # type: ignore[union-attr]
                sent.add(e["event_id"])  # written (or already there from an earlier attempt)
            elif self.fb.get(f"event_acks/{e['event_id']}") is not None:  # type: ignore[union-attr]
                sent.add(e["event_id"])  # already processed by the backend
            else:
                self.api.status()  # raises invalid_device_token if the device was revoked
                raise ApiError(status, "firebase_event_rejected", f"event {e['event_id']} was refused")
        if sent:
            self.store.mark_sent(sent)
            report["uploaded"] += len(sent)
        acks = self.fb.get("event_acks") or {}  # type: ignore[union-attr]
        pending = {e["event_id"] for e in self.store.queue()}
        results = {eid: (a.get("result", "accepted"), a.get("reason")) for eid, a in acks.items() if eid in pending}
        if results:
            self._confirm(results, report)

    def _run_commands(self, report: dict) -> None:
        cmds = self.fb.get("commands") or {}  # type: ignore[union-attr]
        acked = self.fb.get("command_acks") or {}  # type: ignore[union-attr]
        for cid, c in sorted(cmds.items()):
            if cid in acked:
                continue
            if c.get("type") == "identify":
                self._identify_until = self.clock() + timedelta(seconds=30)
                self.led.set("identify")
                self.audio.play("confirm")
                self.say("*** IDENTIFY: status light blinking on this device ***")
            # sync_now / config_updated: this sync has already fetched the latest config
            self.fb.put(f"command_acks/{cid}", {"done_at": {".sv": "timestamp"}, "result": "ok"})  # type: ignore[union-attr]
            report.setdefault("commands", []).append(c.get("type"))

    def set_wifi(self, on: bool) -> None:
        self.wifi.connected = on
        self.refresh_idle()
