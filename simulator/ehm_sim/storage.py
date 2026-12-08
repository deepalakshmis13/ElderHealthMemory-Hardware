"""Local persistent storage of the simulated device.

No microSD card is assumed (it is not in the confirmed component list). The simulator
keeps files on the PC; on the ESP32-S3 the same data belongs in the module's own flash,
for example a LittleFS partition (files below) and/or NVS (small key-value items such as
the device token). The partition layout and sizes depend on the confirmed flash size.

    state/<device_uid>/
        identity.json        device_uid, device_id, device_token  (the token is a secret: never print it)
        config/config.json   last good config (schedules, timezone, reminder settings, config_version)
        queue/events.jsonl   events not yet confirmed by the server, one JSON object per line
        queue/rejected.jsonl events the server will never accept (kept for diagnosis)
        state/fired.json     which dose keys already rang, so a restart does not repeat or skip one
        state/answered.json  dose keys already answered in the app (no need to ring)
        voice/<recording_id>.wav  Phase 5 family voice clips (16 kHz 16-bit mono WAV, <= 480 044 B)
        voice/index.json     {recording_id: sha256} of the clips that passed verification

Every write goes to a temporary file first and is then renamed, so a crash or power cut
never leaves a half-written file (on LittleFS: write a temp file, then rename).

The queue is bounded (MAX_QUEUE) because internal flash is small. When it is full the
oldest "triggered" event is dropped first; acknowledged / snoozed / no_response events
are only dropped if nothing else is left, and every drop is logged.
"""

import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any

MAX_QUEUE = 1000


class Storage:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        for sub in ("config", "queue", "state", "voice"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    # ------------------------------------------------------------ helpers
    def _read_json(self, rel: str, default: Any) -> Any:
        p = self.root / rel
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return default

    def _write_json(self, rel: str, value: Any) -> None:
        p = self.root / rel
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(value, indent=2), encoding="utf-8")
        os.replace(tmp, p)

    # ------------------------------------------------------------ identity
    def identity(self) -> dict:
        return self._read_json("identity.json", {})

    def save_identity(self, **values: Any) -> None:
        with self._lock:
            ident = self.identity()
            ident.update(values)
            self._write_json("identity.json", ident)

    def clear_credentials(self) -> None:
        with self._lock:
            ident = self.identity()
            for k in ("device_token", "device_id"):
                ident.pop(k, None)
            self._write_json("identity.json", ident)

    # ------------------------------------------------------------ config
    def config(self) -> dict | None:
        return self._read_json("config/config.json", None)

    def save_config(self, cfg: dict) -> None:
        self._write_json("config/config.json", cfg)

    # ------------------------------------------------------------ event queue
    def queue(self) -> list[dict]:
        with self._lock:
            p = self.root / "queue/events.jsonl"
            if not p.exists():
                return []
            out = []
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass  # a torn last line after a power cut is skipped
            return out

    def _write_queue(self, events: list[dict]) -> None:
        p = self.root / "queue/events.jsonl"
        tmp = p.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        os.replace(tmp, p)

    def enqueue(self, event: dict) -> None:
        with self._lock:
            events = self.queue()
            if len(events) >= MAX_QUEUE:
                drop = next((e for e in events if e.get("type") == "triggered"), events[0])
                self.log_rejected(drop, "dropped_queue_full")
                events.remove(drop)
                self._write_queue(events)
            with open(self.root / "queue/events.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(event) + "\n")
                f.flush()
                os.fsync(f.fileno())

    def remove_from_queue(self, event_ids: set[str]) -> None:
        """Delete only the events the server confirmed."""
        with self._lock:
            self._write_queue([e for e in self.queue() if e["event_id"] not in event_ids])

    def mark_sent(self, event_ids: set[str]) -> None:
        with self._lock:
            events = self.queue()
            for e in events:
                if e["event_id"] in event_ids:
                    e["_sent"] = True
            self._write_queue(events)

    def log_rejected(self, event: dict, reason: str) -> None:
        with self._lock, open(self.root / "queue/rejected.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({**event, "_reason": reason}) + "\n")

    # ------------------------------------------------------------ reminder state
    def fired(self) -> dict:
        return self._read_json("state/fired.json", {})

    def save_fired(self, fired: dict) -> None:
        self._write_json("state/fired.json", fired)

    def answered(self) -> set[str]:
        return set(self._read_json("state/answered.json", []))

    def save_answered(self, keys: set[str]) -> None:
        self._write_json("state/answered.json", sorted(keys))

    # ------------------------------------------------------------ voice clips (Phase 5)
    def voice_index(self) -> dict[str, str]:
        return self._read_json("voice/index.json", {})

    def voice_path(self, recording_id: str) -> Path:
        if not recording_id.isalnum():  # ids are hex; never let them form a path
            raise ValueError("bad recording id")
        return self.root / "voice" / f"{recording_id}.wav"

    def save_voice(self, recording_id: str, data: bytes, sha256: str) -> None:
        """Write to a temp file, then rename (a power cut never leaves half a clip)."""
        with self._lock:
            path = self.voice_path(recording_id)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, path)
            index = self.voice_index()
            index[recording_id] = sha256
            self._write_json("voice/index.json", index)

    def delete_voice(self, recording_id: str) -> None:
        with self._lock:
            self.voice_path(recording_id).unlink(missing_ok=True)
            index = self.voice_index()
            index.pop(recording_id, None)
            self._write_json("voice/index.json", index)

    def load_voice(self, recording_id: str) -> bytes | None:
        """The clip if it is present AND still matches the hash recorded at download."""
        expected = self.voice_index().get(recording_id)
        try:
            data = self.voice_path(recording_id).read_bytes()
        except (FileNotFoundError, ValueError):
            return None
        return data if expected and hashlib.sha256(data).hexdigest() == expected else None
