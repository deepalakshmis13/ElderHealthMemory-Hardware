# Phase 4 — Device API, Firebase real-time transport, hardware simulator

## Scope
Implemented: device registration and pairing, per-device credentials, revocation and
re-pairing, the HTTPS device API (`/api/device/v1`), an optional Firebase Realtime Database
transport bridged by the backend, offline-aware dose handling, a Python ESP32-S3 simulator, and
the caretaker **Devices** page.

Not in this phase: firmware, GPIO/driver code, voice clips (Phase 5), push/SMS/email, OCR/ML,
wellbeing, deployment.

## Architecture
React → FastAPI → MongoDB stays as before; MongoDB is the source of truth. Devices talk to the
backend over HTTPS and, when `FIREBASE_ENABLED=true`, also through Firebase Realtime Database
(a mailbox per device, written/read by the backend's Admin SDK sync job). Full contract:
[HARDWARE_INTEGRATION_GUIDE.md](HARDWARE_INTEGRATION_GUIDE.md). Firebase setup:
[FIREBASE_SETUP.md](FIREBASE_SETUP.md).

## Database changes (MongoDB, additive only)
| Change | Details |
|---|---|
| New collection `devices` | uid, status (unpaired/paired/revoked), patient, hashed claim secret / pairing code / token, pairing and revocation audit fields, last heartbeat, sync markers, Firebase markers. Indexes: unique `device_uid`; unique partial `token_hash`, `pairing_code_hash`; one paired device per patient. |
| New collection `device_events` | raw device inbox, unique `(device_id, event_id)`, outcome, transport (`https`/`firebase`). |
| `adherence_events` | device events stored with `source=device`, `report_kind=device`; new type `no_response`. |
| API `DoseOut` | new field `awaiting_device` (dose overdue but the device has not synced). |
| `audit_logs` | `device.paired`, `device.revoked` entries. |

No existing documents were modified or deleted by the migration (there is none: new collections only).

## API
Caretaker (user JWT): `GET /api/devices`, `GET /api/patients/{pid}/devices`,
`POST /api/patients/{pid}/devices/pair`, `POST /api/patients/{pid}/devices/{id}/revoke`,
`POST /api/patients/{pid}/devices/{id}/commands` (`sync_now` | `identify`, Firebase only).
All require the `manage` permission (guardians and patients cannot see or change devices);
`GET /api/devices` lists the devices of the patients the user manages.

Device (`/api/device/v1`): `POST /register`, `POST /claim`, `GET /config`,
`GET /doses/upcoming`, `POST /events`, `POST /heartbeat`, `POST /firebase-token`, `GET /status`.

## Safety rules
* Device events can never make a dose `taken` or `skipped`.
* Upgrade-only status (`scheduled < triggered < snoozed < acknowledged`); app answers are final.
* Event IDs are idempotent across both transports; timestamps from the device are preserved
  next to the server receipt time and transport.
* Missed-dose rule waits for an offline device to catch up (`queue_len: 0` after the deadline).

## Configuration
`DEVICE_PAIRING_MINUTES`, `DEVICE_OFFLINE_MINUTES`, `PAIRING_MAX_FAILURES`,
`PAIRING_LOCKOUT_MINUTES`, `FIREBASE_ENABLED`, `FIREBASE_PROJECT_ID`, `FIREBASE_DATABASE_URL`,
`FIREBASE_CREDENTIALS_FILE`, `FIREBASE_WEB_API_KEY`, `FIREBASE_SYNC_INTERVAL_SECONDS`
(see `backend/.env.example`).

## Tests
| Suite | Runs against |
|---|---|
| `backend/tests/test_devices.py` | HTTPS device API, real MongoDB test DB |
| `backend/tests/test_firebase_bridge.py` | bridge logic against `MemoryStore` (in-memory) |
| `backend/tests/test_firebase_rules_static.py` | static consistency of the rules file with the code |
| `backend/tests/test_firebase_emulator.py` | **Firebase Emulator Suite** (rules enforcement, real Admin SDK, custom-token sign-in) — skipped unless emulators run |
| `simulator/tests/test_simulator.py` | simulator unit tests + end-to-end against a real backend process; one test needs the emulators |
| `frontend/src/pages/devices.test.jsx` | Devices page, offline dose badge |

## Known limitations
* Live Firebase has **not** been tested against a real project (needs the Console steps).
* Online/offline is derived from `last_seen` (no Firebase presence / onDisconnect).
* One paired device per patient.
* Alerts are in-app only.
* The simulator polls Firebase over REST; firmware may use streaming instead.
