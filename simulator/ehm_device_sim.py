"""Elder Health Memory - ESP32 reminder device simulator (interactive).

Run from the project root with the backend's Python (it includes time-zone data):

    backend\\.venv\\Scripts\\python simulator\\ehm_device_sim.py
    backend\\.venv\\Scripts\\python simulator\\ehm_device_sim.py --transport firebase

Options: --server URL (default http://127.0.0.1:8000), --device-uid ID,
--state-dir DIR, --transport https|firebase, --poll-seconds N, --heartbeat-seconds N,
--storage-capacity-kb N,
--auth-emulator HOST:PORT and --database-url URL (Firebase emulator only).
"""

import argparse
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ehm_sim.device import SimDevice  # noqa: E402
from ehm_sim.net import ApiError, Offline  # noqa: E402

PRINT_LOCK = threading.Lock()


def say(msg: str) -> None:
    with PRINT_LOCK:
        print(msg, flush=True)


MENU = """
------------------------------------------------------------------
 BUTTONS                         NETWORK / TIME
 1  OK (short press)             6  Wi-Fi ON/OFF (now: {wifi})
 2  LATER (short press: status)  7  Sync now
 3  LATER (hold: snooze)         8  RTC lost power (clock invalid)
 VIEW                            9  Set battery level
 4  OLED screen + LED + audio    TESTING
 5  Upcoming reminders           r  Ring next due dose now (demo)
 s  Device status                q  Show offline event queue
 v  Server view of this device   0  Factory reset   x  Quit
------------------------------------------------------------------"""


def pair(dev: SimDevice) -> bool:
    while True:
        try:
            code = dev.register()
        except Offline as e:
            say(f"Cannot reach the server ({e}). Is the backend running? Retrying in 10 s (Ctrl+C to quit)...")
            time.sleep(10)
            continue
        except ApiError as e:
            say(f"Registration refused: {e.message}")
            return False
        say("\n+------------------------------+")
        say(f"|   PAIRING CODE:  {code[:3]} {code[3:]}     |")
        say("+------------------------------+")
        say("Caretaker: open Devices in the web app, choose the patient and enter this code.")
        say("Waiting for pairing (checking every 10 s; code valid 10 minutes; Ctrl+C to quit)...")
        try:
            while True:
                time.sleep(10)
                try:
                    if dev.poll_claim():
                        return True
                except Offline:
                    say("  (server unreachable, still waiting)")
        except ApiError as e:
            if e.status == 410:
                say("The code expired. Getting a new one...")
                continue
            say(f"Pairing failed: {e.message}")
            return False


def show_status(dev: SimDevice) -> None:
    cfg = dev.config() or {}
    say(f"Device {dev.uid}  id={dev.device_id or '-'}  transport={dev.transport}")
    say(f"Paired: {'yes' if dev.paired else 'no'}   Wi-Fi: {'ON' if dev.wifi.connected else 'OFF'}   "
        f"Battery: {dev.battery_pct}%   Clock: {'valid' if dev.rtc.valid else 'NOT SET'} ({dev.rtc.source or '-'})")
    say(f"Config version: {cfg.get('config_version', '-')}   Time zone: {cfg.get('timezone', '-')}   "
        f"Schedules: {len(cfg.get('schedules', []))}")
    say(f"Queued events: {len(dev.store.queue())}   Last sync: "
        f"{dev.last_sync.strftime('%H:%M:%S') if dev.last_sync else 'never'}   Ringing: {dev.ringing or 'no'}")
    if dev.last_error:
        say(f"Last error: {dev.last_error}")


def show_hardware(dev: SimDevice) -> None:
    say("OLED:")
    say(dev.display.render())
    say(f"LED: {dev.led.state} ({dev.led.PATTERNS[dev.led.state]})")
    last = ", ".join(f"{a} {c}" for a, c in dev.audio.log[-5:]) or "nothing yet"
    say(f"Audio (I2S) last events: {last}")
    say(f"Clock: {'valid' if dev.rtc.valid else 'NOT SET'} (source: {dev.rtc.source or '-'})")


def show_upcoming(dev: SimDevice) -> None:
    doses = dev.planned(hours=24, back_minutes=60)
    if not doses:
        say("No reminders in the next 24 hours (or no config yet - try 7 Sync now).")
        return
    fired, answered = dev.store.fired(), dev.store.answered()
    tz = (dev.config() or {}).get("timezone", "")
    say(f"Reminders (times in {tz}):")
    for d in doses:
        state = fired.get(d.dose_key, {}).get("state") or ("answered in app" if d.dose_key in answered else "")
        say(f"  {d.local_date} {d.local_time}  {d.medication_name} - {d.dose_text}  {state}")


def show_queue(dev: SimDevice) -> None:
    q = dev.store.queue()
    say(f"{len(q)} event(s) waiting for server confirmation (device storage: {dev.store.root / 'queue'}):")
    for e in q:
        say(f"  {e['event_id']}  {e['type']:<13} {e['dose_key'].split('|', 1)[1]}  at {e['occurred_at']}"
            f"{'  (sent, awaiting ack)' if e.get('_sent') else ''}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Elder Health Memory ESP32 device simulator")
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    ap.add_argument("--device-uid", default="SIM-ESP32-0001")
    ap.add_argument("--state-dir", default=str(Path(__file__).resolve().parent / "state"))
    ap.add_argument("--transport", choices=["https", "firebase"], default="https")
    ap.add_argument("--poll-seconds", type=int, default=60)
    ap.add_argument("--heartbeat-seconds", type=int, default=300)
    ap.add_argument("--storage-capacity-kb", type=int, default=None,
                    help="Report free storage in heartbeats (simulation only; no storage size is assumed)")
    ap.add_argument("--auth-emulator", default=None, help="Firebase Auth emulator host:port (local testing)")
    ap.add_argument("--database-url", default=None, help="Override database URL, e.g. emulator http://127.0.0.1:9000?ns=demo-ehm-default-rtdb")
    args = ap.parse_args()

    dev = SimDevice(args.server, args.device_uid, args.state_dir, transport=args.transport,
                    auth_emulator=args.auth_emulator, database_url=args.database_url,
                    poll_seconds=args.poll_seconds, heartbeat_seconds=args.heartbeat_seconds,
                    storage_capacity_kb=args.storage_capacity_kb, say=say)
    say(f"== Elder Health Memory device simulator ==  ({args.device_uid}, {args.transport})")
    say("Booting... clock from RTC, storage OK, Wi-Fi connecting...")
    try:
        if not dev.paired and not pair(dev):
            return 1
        say("Syncing...")
        say(f"  {dev.sync()}")
    except KeyboardInterrupt:
        return 0

    stop = threading.Event()

    def ticker() -> None:
        while not stop.is_set():
            try:
                if dev.paired:
                    dev.tick()
            except Exception as e:  # noqa: BLE001 - keep the device running
                say(f"(background error: {e})")
            stop.wait(1)

    threading.Thread(target=ticker, daemon=True).start()
    try:
        while True:
            say(MENU.format(wifi="ON" if dev.wifi.connected else "OFF"))
            choice = input("> ").strip().lower()
            if choice == "1":
                say(dev.press("OK"))
            elif choice == "2":
                say(dev.press("LATER", held_seconds=0.2))
            elif choice == "3":
                say(dev.press("LATER", held_seconds=3.0))
            elif choice == "4":
                show_hardware(dev)
            elif choice == "5":
                show_upcoming(dev)
            elif choice == "s":
                show_status(dev)
            elif choice == "v":
                try:
                    say(str(dev.api.status()))
                except (Offline, ApiError) as e:
                    say(f"Unavailable: {e}")
            elif choice == "6":
                dev.set_wifi(not dev.wifi.connected)
                say(f"Wi-Fi is now {'ON - stored events will be uploaded on the next sync' if dev.wifi.connected else 'OFF - events will be stored on the device'}.")
            elif choice == "7":
                say(f"Sync result: {dev.sync()}")
            elif choice == "8":
                dev.rtc.power_loss()
                dev.refresh_idle()
                say("RTC lost its time. Reminders are paused until the clock is set from the network (Wi-Fi ON + sync).")
            elif choice == "9":
                try:
                    dev.battery_pct = max(0, min(100, int(input("Battery % (0-100): "))))
                except ValueError:
                    say("Enter a number.")
            elif choice == "r":
                d = dev.ring_next_due()
                if not d:
                    say("No dose due within the next hour (or the clock is not set). Add a schedule time a few minutes from now in the web app, then 7 Sync now.")
            elif choice == "q":
                show_queue(dev)
            elif choice == "0":
                if input("Forget pairing on this simulated device? (yes/no) ").strip().lower() == "yes":
                    dev.forget_pairing()
                    if not pair(dev):
                        return 1
                    say(f"  {dev.sync()}")
            elif choice == "x":
                return 0
            if not dev.paired:
                say("Device is not paired. Starting pairing...")
                if not pair(dev):
                    return 1
                say(f"  {dev.sync()}")
    except (KeyboardInterrupt, EOFError):
        return 0
    finally:
        stop.set()
        if dev.store.queue():
            say(f"{len(dev.store.queue())} event(s) stay queued on disk and will be sent next time.")


if __name__ == "__main__":
    sys.exit(main())
