# ESP32-S3 reminder device simulator

A Python stand-in for the reminder device. It implements the device contract in
`docs/HARDWARE_INTEGRATION_GUIDE.md` and serves as the reference client for the firmware.
Standard library only; run it with the backend's virtual environment (it provides time-zone data).

It simulates two buttons (OK, LATER with short press and hold), the OLED (text screen),
a logical status LED, I2S audio playback events, the RTC (valid / lost power / set from network
time), Wi-Fi on/off, local persistent storage (files under `simulator/state/<device_uid>/`,
standing in for ESP32 flash: NVS / LittleFS; no microSD assumed), the offline event queue and
reconnection.

It never sends `taken` or `skipped`, and contains no Firebase service-account material: it signs in
to Firebase with a per-device custom token issued by the backend.

## Run

Backend and MongoDB running (see the main README). From `D:\ElderHealthMemory`:

```
backend\.venv\Scripts\python simulator\ehm_device_sim.py
backend\.venv\Scripts\python simulator\ehm_device_sim.py --transport firebase
backend\.venv\Scripts\python simulator\ehm_device_sim.py --device-uid SIM-ESP32-0002 --poll-seconds 15
```

Options: `--server URL` (default `http://127.0.0.1:8000`), `--device-uid`, `--state-dir`,
`--transport https|firebase`, `--poll-seconds` (default 60), `--heartbeat-seconds` (300),
`--storage-capacity-kb N` (report free storage; no size assumed otherwise),
`--auth-emulator HOST:PORT` and `--database-url URL` (Firebase emulator only).

On first start it shows a pairing code. In the web app: **Devices → Pair a new device**, choose
the patient, enter the code. The simulator then syncs.

## Menu

| Key | Action |
|---|---|
| `1` | OK button (short press): acknowledge a ringing reminder / show next medicine |
| `2` | LATER short press: show status (does not snooze) |
| `3` | LATER hold: snooze a ringing reminder |
| `4` | Show OLED screen, LED state, recent audio events, clock state |
| `5` | Upcoming reminders (from the stored config rules) |
| `s` | Device status |
| `v` | Server view of this device (`GET /status`) |
| `6` | Wi-Fi on/off |
| `7` | Sync now |
| `8` | RTC lost power (clock invalid until network time) |
| `9` | Set battery level |
| `r` | Ring the next dose due within the hour now (demo) |
| `q` | Show the offline event queue |
| `0` | Factory reset (forget pairing) |
| `x` | Quit (queued events stay on disk) |

## Manual test script

1. Add a schedule time 3–5 minutes from now in the web app; press `7` (sync), then `5`.
2. Wait for the reminder (or press `r`). Press `3` (snooze), then later `1` (OK).
   The dose shows "Reminder seen – not confirmed taken" in the app — never "taken".
3. Press `6` (Wi-Fi off), ring and acknowledge another dose, `q` shows queued events.
   Quit with `x`, start again (queue survives), press `6` (Wi-Fi on): events upload, queue empties.
4. Press `8`: OLED shows CLOCK NOT SET and reminders pause; `7` with Wi-Fi on restores it.
5. Revoke the device in the app; the next sync shows NOT PAIRED and pairing starts again.

## Tests

```
backend\.venv\Scripts\python -m pytest -c simulator\pytest.ini simulator\tests -v
```
The integration tests start their own backend on port 8002 with a throwaway database
(`ehm_sim_test`, dropped afterwards). The Firebase test needs the emulators (see `docs/FIREBASE_SETUP.md`).
