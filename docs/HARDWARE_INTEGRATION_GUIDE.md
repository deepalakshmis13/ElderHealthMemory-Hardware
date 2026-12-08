# Elder Health Memory — Hardware Integration Guide (ESP32-S3 reminder device)

Version: Phase 4 (device API `v1`). Audience: the firmware / hardware developer.

This guide describes **exactly what the backend implements today**. Every route, field,
event name and Firebase path below exists in the code (`backend/app/routers/devices.py`,
`backend/app/schemas/devices.py`, `backend/app/services/firebase_bridge.py`,
`firebase/database.rules.json`) and is exercised by the tests and the Python simulator
(`simulator/`). If this document and the code ever disagree, the code wins — please report it.

What this guide deliberately does **not** contain: GPIO pin numbers, bus addresses, display
resolution, LED colours, audio codec / amplifier parts, power or any electrical specification.
Those depend on the confirmed hardware design and are the hardware developer's decision.

---

## 1. Architecture

```
 ┌──────────────┐  HTTPS (JWT)   ┌──────────────────────────┐   MongoDB (source of truth)
 │ React web app│ ─────────────▶ │ FastAPI backend          │ ◀──────────────────────────▶
 └──────────────┘                │  - device API /api/device/v1 (HTTPS, device token)
                                 │  - Firebase bridge (Admin SDK, backend-only credentials)
                                 └───────┬──────────────────┘
                                         │ Admin SDK (sync job, every FIREBASE_SYNC_INTERVAL_SECONDS)
                                         ▼
                                 ┌──────────────────────────┐
                                 │ Firebase Realtime DB      │  real-time transport only
                                 │ + Firebase Auth           │  (no history, no patient records)
                                 └───────▲──────────────────┘
                                         │ Firebase ID token (custom-token sign-in), own subtree only
 ┌───────────────────────────────────────┴──┐
 │ ESP32-S3 device: 2 buttons, OLED, LED,   │── HTTPS (device token) ──▶ /api/device/v1
 │ RTC, I2S audio, local persistent storage │
 └──────────────────────────────────────────┘
```

* **MongoDB is authoritative** for patients, medicines, schedules, dose status and history.
* **Firebase Realtime Database is only a mailbox** between the backend and one device:
  config and planned doses go down, events and status go up. Processed events are deleted
  from Firebase; their permanent record is in MongoDB.
* The **HTTPS device API is always available** and is functionally complete on its own
  (it is what the simulator's default `https` transport uses). Firebase adds push-style
  delivery (config changes, commands) and is enabled with `FIREBASE_ENABLED=true`.
* The device needs HTTPS in every case: pairing, and obtaining its Firebase token, are HTTPS only.
* The backend decides dose status. The device only reports what happened at the device.

### Two transports, one contract

| Purpose | HTTPS transport | Firebase transport |
|---|---|---|
| Pairing | `POST /register`, `POST /claim` | (same, HTTPS) |
| Firebase sign-in | — | `POST /firebase-token` → `signInWithCustomToken` |
| Get config | `GET /config` (ETag) | read `devices/{id}/config` |
| Upcoming doses | `GET /doses/upcoming` | read `devices/{id}/doses` |
| Send events | `POST /events` (batch ≤ 50) | write `devices/{id}/events/{event_id}`, read `event_acks` |
| Heartbeat | `POST /heartbeat` | write `devices/{id}/status` |
| Commands | — | read `devices/{id}/commands`, write `command_acks` |
| Clock reference | `server_time` in `/status`, `/config`, `/heartbeat` | (use SNTP) |

Both transports feed the **same** processing code; an event sent on both is counted once.

---

## 2. Device identity and credentials

| Item | What it is | Where it lives | Secret? |
|---|---|---|---|
| `device_uid` | Stable hardware ID chosen by firmware, 6–64 chars `[A-Za-z0-9][A-Za-z0-9_\-:.]{5,63}` — e.g. derived from the chip's factory MAC | Generated at boot | No |
| `claim_secret` | One-time secret from `/register`, proves the device that registered is the one claiming | **RAM only** until claimed | Yes |
| `pairing_code` | 6 digits shown on the OLED, 10 minutes, single use | RAM / display | Short-lived |
| `device_token` | Long-lived API credential, prefix `ehmd_` (server stores only its SHA-256) | Persistent storage (see §11) | **Yes** |
| Firebase ID token | 1 h token from Firebase Auth (via custom token) | RAM only | Yes |
| Firebase Web API key | Public project identifier, returned by `/firebase-token` | RAM | No (not a secret) |

### Credentials that must NEVER be on the device

The **Firebase service-account private key** (Admin SDK JSON) stays on the backend server only.
It must never appear in firmware, the simulator, the frontend, Git, or this guide. The device
never needs it: the backend mints a **custom token for that one device** (`uid = device_<device_id>`,
claims `{device_id, role: "device"}`), and the security rules confine that identity to
`devices/<device_id>`. Nothing shared is compiled into firmware — every device earns its own
credential by being paired by a caretaker.

### Safe per-device provisioning procedure

1. Flash the **same generic firmware** on every unit. It contains the backend base URL and the
   CA certificate(s) to validate HTTPS. **No keys, tokens or Firebase credentials.**
2. On first boot the device derives `device_uid` from its hardware ID and calls `POST /register`.
3. It shows the 6-digit code. A caretaker logged in to the web app enters it on
   **Devices → Pair a new device**, choosing the patient. (The caretaker must have the
   `manage` permission for that patient.)
4. The device polls `POST /claim` with its `claim_secret`; once paired it receives `device_token`
   and stores it in protected persistent storage.
5. For Firebase, the device exchanges `device_token` for a custom token (`POST /firebase-token`)
   whenever it needs a new Firebase session.
6. To decommission / reassign: caretaker presses **Revoke** (token and Firebase access stop
   immediately), then the device is factory-reset and paired again (new token).

Recommended on production hardware (decide with the hardware design; not assumed here):
enable ESP32-S3 **flash encryption** and **NVS encryption** so a stolen unit's flash cannot be
read, and **secure boot**. Never print the device token on serial logs or the OLED.

---

## 3. Pairing sequence

```
Device                                   Backend                         Caretaker (web app)
  │ POST /api/device/v1/register  ─────────▶│
  │ ◀── 201 {pairing_code, claim_secret,     │
  │          expires_at, poll_interval_s}    │
  │ OLED: "PAIRING CODE 482 913"             │
  │                                          │ ◀── POST /api/patients/{pid}/devices/pair
  │                                          │      {pairing_code:"482913", label:"Bedroom"}
  │ POST /claim (every 10 s) ──────────────▶ │
  │ ◀── 202 {status:"waiting"}  (until paired)
  │ ◀── 200 {status:"paired", device_id, device_token, patient_first_name}
  │ store device_token; forget claim_secret
  │ GET /config, GET /doses/upcoming, POST /heartbeat   (or Firebase: POST /firebase-token …)
```

* `/register` again while **unpaired** issues a fresh code (old one invalid).
* `/register` while **paired** → `409 device_already_paired` (revoke in the app first).
* `/claim` with an expired code → `410 pairing_expired` → call `/register` again.
* If the `200` response is lost, call `/claim` again with the same `claim_secret`: a new token
  is issued, **until the first authenticated request with a token** — after that `/claim`
  answers `401 invalid_claim` and the claim secret is erased.
* One patient has at most one paired device (`409 patient_has_device` when pairing a second).
* Limits: `/register` max 10 per `device_uid` per hour (`429 too_many_requests`, `Retry-After`);
  pairing in the app: 5 wrong codes per caretaker per 15 min (`429 too_many_attempts`).

---

## 4. HTTPS API contract (`/api/device/v1`)

Base URL: `https://<backend-host>/api/device/v1` (development: `http://127.0.0.1:8000/api/device/v1`).
JSON, UTF-8. Timestamps are ISO-8601 **with a UTC offset** (e.g. `2026-12-07T02:31:00+00:00`).
All routes except `/register` and `/claim` need `Authorization: Bearer <device_token>`.

Errors always look like:
```json
{"error": {"code": "invalid_device_token", "message": "Device is not paired or its token was revoked. Pair the device again.", "details": null}}
```
Validation errors are `422` with `code: "validation_error"` and field details.

### 4.1 `POST /register` → 201
Request:
```json
{"device_uid": "ESP32S3-7CDFA1B2C3D4", "firmware_version": "1.0.0"}
```
`firmware_version` optional, ≤ 40 chars. Extra fields are refused (422).
Response:
```json
{"pairing_code": "482913", "expires_at": "2026-12-07T02:40:00Z", "claim_secret": "…43 chars…", "poll_interval_s": 10}
```
Errors: 409 `device_already_paired`, 409 `registration_conflict` (retry), 429 `too_many_requests`, 422.

### 4.2 `POST /claim` → 202 / 200
Request:
```json
{"device_uid": "ESP32S3-7CDFA1B2C3D4", "claim_secret": "<from /register>"}
```
202 (waiting):
```json
{"status": "waiting", "device_id": null, "device_token": null, "patient_first_name": null, "poll_interval_s": 10}
```
200 (paired):
```json
{"status": "paired", "device_id": "6753a1c2e4b0a1b2c3d4e5f6", "device_token": "ehmd_…", "patient_first_name": "Radha", "poll_interval_s": 10}
```
Errors: 401 `invalid_claim`, 410 `pairing_expired`.

### 4.3 `GET /config` → 200 / 304
Send `If-None-Match: "<config_version you have>"`; the response carries `ETag: "<version>"`.
`304` (no body) = unchanged.
```json
{
  "config_version": 7,
  "server_time": "2026-12-07T02:00:05Z",
  "patient_first_name": "Radha",
  "timezone": "Asia/Kolkata",
  "language": "English",
  "reminder": {"snooze_minutes": 10, "max_snoozes": 2, "repeat_every_min": 5, "max_repeats": 3},
  "schedules": [
    {
      "schedule_id": "6753a0f1e4b0a1b2c3d4e5aa",
      "medication_id": "6753a0e9e4b0a1b2c3d4e5a9",
      "medication_name": "Metformin",
      "medication_strength": "500 mg",
      "dose_text": "1 tablet",
      "instructions": "After breakfast",
      "times": ["08:00", "20:00"],
      "days_of_week": [0, 1, 2, 3, 4, 5, 6],
      "start_date": "2026-12-01",
      "end_date": null,
      "grace_minutes": 60,
      "voice_recording_id": "6753a1aae4b0a1b2c3d4e5b1"
    }
  ],
  "audio_manifest": [
    {
      "recording_id": "6753a1aae4b0a1b2c3d4e5b1",
      "sha256": "9f2c…(64 hex chars)",
      "size_bytes": 105644,
      "duration_s": 3.3,
      "format": "wav_pcm_s16le_mono_16000",
      "path": "/api/device/v1/audio/6753a1aae4b0a1b2c3d4e5b1"
    }
  ],
  "default_recording_id": null
}
```
* `times` are **wall-clock times in `timezone`** (IANA name). `days_of_week`: 0 = Monday … 6 = Sunday.
* `start_date` / `end_date` inclusive, local dates. `end_date: null` = no end.
* Phase 5 voice clips (details in §17):
  * `voice_recording_id`: the family clip for this schedule, or `null` (use the default clip).
  * `default_recording_id`: the clip for schedules without their own clip, or `null`.
  * `audio_manifest`: **every** clip the device must keep. Download what is missing or has a different
    `sha256`. Delete any cached clip not listed.
* Only the data needed for reminders is sent: first/preferred name, time zone, language,
  medicine name/strength/dose/instructions. No date of birth, address, phone, surname or patient ID.

### 4.4 `GET /doses/upcoming?hours=24` → 200
`hours` 1–48 (default 24). Planned doses with their **current server status**:
```json
[
  {"dose_id": "6753a2aae4b0a1b2c3d4e600", "dose_key": "6753a0f1e4b0a1b2c3d4e5aa|2026-12-07|08:00",
   "schedule_id": "6753a0f1e4b0a1b2c3d4e5aa", "medication_id": "6753a0e9e4b0a1b2c3d4e5a9",
   "local_date": "2026-12-07", "local_time": "08:00", "scheduled_at": "2026-12-07T02:30:00Z",
   "medication_name": "Metformin", "dose_text": "1 tablet", "instructions": "After breakfast",
   "status": "scheduled"}
]
```
Use it to skip ringing a dose that is already answered in the app (`status` not in
`scheduled | triggered | snoozed`). Reminders must still come from the **config rules**
(§7) so the device keeps working offline.

### 4.5 `POST /events` → 200
Request (1–50 events):
```json
{"events": [
  {"event_id": "C3D4-1f2e3d4c5b6a7980", "dose_key": "6753a0f1e4b0a1b2c3d4e5aa|2026-12-07|08:00",
   "type": "acknowledged", "occurred_at": "2026-12-07T02:31:12+00:00",
   "config_version": 7, "time_source": "ntp"}
]}
```
Response:
```json
{"accepted": ["C3D4-1f2e3d4c5b6a7980"], "duplicates": [], "rejected": [], "server_time": "2026-12-07T02:31:15Z"}
```
Delete from the local queue every id in `accepted` **and** `duplicates`; move ids in `rejected`
(`[{"event_id": "...", "reason": "..."}]`) to a local "rejected" log — they will never be accepted.
See §6 for fields and §12 for reasons.

### 4.6 `POST /heartbeat` → 200
Request (all optional except as noted; unknown fields → 422):
```json
{"battery_pct": 87, "wifi_rssi": -61, "storage_free_kb": 1200, "queue_len": 0,
 "time_valid": true, "config_version": 7, "firmware_version": "1.0.0"}
```
| Field | Type / range |
|---|---|
| `battery_pct` | int 0–100 or omit (no battery) |
| `wifi_rssi` | int −127…0 |
| `storage_free_kb` | int ≥ 0, free space of the device's own persistent storage, if known |
| `queue_len` | int ≥ 0, **events not yet confirmed by the server** (default 0) |
| `time_valid` | bool, is the clock set (default true) |
| `config_version` | int ≥ 0, config the device is running |
| `firmware_version` | string ≤ 40 |
| `cached_recording_ids` | list of recording ids stored locally **and verified** (Phase 5); the app shows "On the device" |

Response:
```json
{"server_time": "2026-12-07T02:31:16Z", "latest_config_version": 7, "config_changed": false}
```
If `config_changed` is true, fetch `/config`.

### 4.7 `GET /status` → 200
```json
{"device_id": "6753a1c2e4b0a1b2c3d4e5f6", "status": "paired", "patient_first_name": "Radha",
 "server_time": "2026-12-07T02:31:20Z", "latest_config_version": 7, "applied_config_version": 7,
 "config_in_sync": true, "last_seen_at": "2026-12-07T02:31:16Z", "queue_len_reported": 0,
 "last_event_at": "2026-12-07T02:31:15Z"}
```

### 4.8 `POST /firebase-token` → 200
No body. Response:
```json
{"custom_token": "<JWT signed by the backend's service account>", "uid": "device_6753a1c2e4b0a1b2c3d4e5f6",
 "device_path": "devices/6753a1c2e4b0a1b2c3d4e5f6",
 "database_url": "https://<project>-default-rtdb.<region>.firebasedatabase.app",
 "web_api_key": "<public web API key>", "expires_in": 3600}
```
Errors: 401 `invalid_device_token` (revoked), 503 `realtime_not_enabled` (server runs without
Firebase: use HTTPS transport), 503 `realtime_unavailable` (retry later).

---

## 5. Firebase Realtime Database

### 5.1 Sign-in
1. `POST /api/device/v1/firebase-token` (device token) → `custom_token`, `web_api_key`, `database_url`, `device_path`.
2. Firebase Auth REST: `POST https://identitytoolkit.googleapis.com/v1/accounts:signInWithCustomToken?key=<web_api_key>`
   body `{"token": "<custom_token>", "returnSecureToken": true}` → `idToken` (1 h), `refreshToken`.
3. Database REST: `<database_url>/<device_path>/<child>.json?auth=<idToken>` (or a Firebase client library).
4. Before the ID token expires, **repeat from step 1** (recommended: the backend re-checks that the
   device is still paired). Using the Firebase `refreshToken` also works, but access is still cut
   off at revocation by the rules (§5.3).

### 5.2 Paths (complete list)

| Path | Written by | Device may | Content |
|---|---|---|---|
| `registry/{device_id}` | backend | nothing (no read, no write) | `{active, config_version, updated_at}` — the rules' on/off switch |
| `devices/{device_id}/config` | backend | read | the `/config` JSON (§4.3) plus `"device_id"` |
| `devices/{device_id}/doses/{dose_id}` | backend | read | planned doses from 2 h ago to 48 h ahead, see below |
| `devices/{device_id}/commands/{cmd_id}` | backend | read | `{"type": "config_updated" \| "sync_now" \| "identify", "created_at": <ms>, "config_version"?: int}` |
| `devices/{device_id}/command_acks/{cmd_id}` | device | create once | `{"done_at": {".sv": "timestamp"}, "result"?: "ok"}` |
| `devices/{device_id}/status` | device | write | heartbeat fields (§4.6, except `cached_recording_ids`) + `"last_seen": {".sv": "timestamp"}` |
| `devices/{device_id}/events/{event_id}` | device | create once | one event (§6) |
| `devices/{device_id}/event_acks/{event_id}` | backend | read | `{"result": "accepted" \| "duplicate" \| "rejected", "reason"?: str, "received_at": <ms>}` |

`doses/{dose_id}` value:
```json
{"dose_id": "6753a2aae4b0a1b2c3d4e600", "dose_key": "6753a0f1e4b0a1b2c3d4e5aa|2026-12-07|08:00",
 "schedule_id": "6753a0f1e4b0a1b2c3d4e5aa", "medication_id": "6753a0e9e4b0a1b2c3d4e5a9",
 "medication_name": "Metformin", "dose_text": "1 tablet", "local_date": "2026-12-07", "local_time": "08:00",
 "scheduled_at": "2026-12-07T02:30:00+00:00", "status": "scheduled", "answered": false}
```
Purpose of `doses`: a convenience copy so the device can skip ringing a dose already answered in
the app (`answered: true`) and can identify a dose by `dose_id`. Reminders still come from `config`.

Housekeeping done by the backend: processed `events` are deleted after their `event_acks` entry
is written; `event_acks` older than 24 h are deleted; a `command` and its `command_ack` are
deleted once acknowledged. After revocation the whole `devices/{device_id}` subtree is deleted.

### 5.3 Security rules (`firebase/database.rules.json`)
* Everything is denied by default; `registry` is unreadable and unwritable for clients.
* A client may read `devices/$deviceId` only if **all** hold:
  `auth.uid === 'device_' + $deviceId`, `auth.token.device_id === $deviceId`,
  `registry/$deviceId/active === true`. So a device can never see another device, and loses
  access the moment the backend sets `active: false` — even with a still-valid ID token.
* `config`, `doses`, `commands`, `event_acks`: `.write: false` for clients (Admin SDK bypasses rules).
* `events/$eventId`: create-only (`!data.exists()`), key `^[A-Za-z0-9_-]{4,64}$`, must contain
  `event_id` (equal to the key), `type` ∈ `triggered|acknowledged|snoozed|no_response`,
  `occurred_at` (string ≤ 40), and `dose_key` (≤ 64) or `dose_id` (24 hex); optional
  `config_version` (number ≥ 0), `time_source` ∈ `ntp|rtc`; no other fields.
* `status`: must contain `last_seen` (must equal the server timestamp → write `{".sv":"timestamp"}`)
  and `queue_len`; optional fields validated as in §4.6; no other fields.
* `command_acks/$cmdId`: create-only, only for an existing command, `done_at` must be the server timestamp.

Deploy the rules with the Firebase CLI (see `docs/FIREBASE_SETUP.md`).

---

## 6. Events (device → backend)

| Field | Required | Notes |
|---|---|---|
| `event_id` | yes | Unique per device, generated once and **reused on every retry**. Use `[A-Za-z0-9_-]`, 4–64 chars (works on both transports; HTTPS also accepts `.` and `:` but Firebase keys do not). Suggested: short device suffix + random hex. |
| `dose_key` | yes* | `"<schedule_id>|<local date YYYY-MM-DD>|<HH:MM>"`, computable offline from the config. |
| `dose_id` | yes* | Alternative to `dose_key` (from `doses`/upcoming). *One of the two is required; `dose_key` wins if both are sent. |
| `type` | yes | `triggered` (reminder started ringing), `acknowledged` (OK pressed while ringing), `snoozed` (LATER held while ringing), `no_response` (rang `max_repeats` times, no press). |
| `occurred_at` | yes | Device clock at the moment it happened, ISO-8601 **with offset**. Never the upload time. |
| `config_version` | no | Config the device was running. |
| `time_source` | no | `ntp` (clock set from network since boot) or `rtc` (running on the RTC only). |

Server-side receipt time (`received_at`), transport (`https`/`firebase`) and device identity are
recorded by the backend; the device does not send them.

### What events do to a dose (backend rules)
* **No device event ever sets a dose to `taken` or `skipped`.** `type: "taken"`/`"skipped"` is
  rejected (`device_cannot_report_taken_or_skipped`). "Taken" is only recorded by the patient or a
  caretaker in the app.
* Status only moves forward: `scheduled → triggered → snoozed → acknowledged`. An older or weaker
  event arriving late is kept in history but does not change the status.
* A dose already `taken`/`skipped` in the app is never changed by a device event.
* A dose already marked `missed` becomes `acknowledged` only if the acknowledgement happened
  before the missed deadline (it was pressed in time but uploaded late).
* `no_response` is recorded; the missed-dose rule decides the status.
* **Offline devices don't cause false "missed":** for a patient with a paired device, a dose is
  marked missed only after the device has reported `queue_len: 0` at or after the dose's missed
  deadline. Until then the app shows "Unknown – device offline".

---

## 7. Reminder behaviour on the device

* Compute today's doses from `config.schedules`: for each schedule active on the local date
  (start/end inclusive, weekday in `days_of_week`), each entry in `times`.
* At the dose time (local, in `config.timezone`): ring → event `triggered`.
* **OK short press** while ringing → `acknowledged`, stop audio, confirmation.
* **LATER long press (hold)** while ringing → `snoozed`; ring again after `snooze_minutes`
  (new `triggered`). At most `max_snoozes` snoozes; after that only OK is accepted.
* No press: repeat every `repeat_every_min`, up to `max_repeats` rings in total, then `no_response`.
* A dose that is past `grace_minutes` after its time when the device first sees it is not rung.
* Do not ring a dose answered in the app (`doses/{id}.answered` or upcoming `status`).
* OK short press when idle: show the next medicine. LATER short press: show status
  (Wi-Fi, queued events, battery, last sync). The hold duration is a firmware setting.
* Remember per dose that it rang / was answered (persistently) so a reboot neither repeats nor skips it.

### Peripheral behaviour (logical, no pins)
| Peripheral | Behaviour implemented in the simulator (`simulator/ehm_sim/hardware.py`) |
|---|---|
| OLED | Idle: clock + next medicine + network/queue. Ringing: time, medicine, dose, button hint. Pairing: 6-digit code. Clock not set: "CLOCK NOT SET". |
| LED | Logical patterns: `pairing`, `reminder`, `snoozed`, `offline`, `clock_error`, `identify`, `ok`, `off`. Map to the real LED(s) as the hardware allows. |
| I2S audio | Playback events: `chime` then a message on each ring (`voice:<recording_id>` from local storage, otherwise `builtin:reminder`), `confirm` on OK/pairing/identify, `snooze` on snooze; `stop` when answered. The simulator checks the clip's WAV format and logs its duration; it does **not** drive a speaker. |
| Buttons | OK and LATER, short press and long press (hold). |
| RTC | See §9. |

---

## 8. Offline queue, retries and duplicates

1. **Write every event to persistent storage before trying to send it.**
2. Upload oldest first:
   * HTTPS: `POST /events` in batches of ≤ 50.
   * Firebase: `PUT events/{event_id}`; then read `event_acks`.
3. Delete a queued event **only** after the server confirms it (`accepted`, `duplicate`, or
   `rejected` → move to a rejected log). Timeouts / network errors: keep it and retry later with
   the **same** `event_id` — the server answers `duplicate` if it already has it.
4. Firebase specifics: a re-`PUT` of an event that is still in `events/` is refused by the
   create-only rule (treat "already exists" as sent); after the backend processes it, the event is
   gone and `event_acks/{event_id}` holds the result.
5. Reconnect order: **clock → upload queue → config → upcoming/answered doses → heartbeat**.
   The heartbeat reports `queue_len` after the upload; `queue_len: 0` lets the server finalise
   missed doses.
6. Retry with back-off (suggested 10 s, 30 s, 60 s, then every 5 min) — values are firmware choices.
7. The queue must be bounded (internal flash is small). The simulator keeps ≤ 1000 events and, when
   full, drops the oldest `triggered` first, logging every drop. Choose a bound that fits the
   chosen storage.

---

## 9. Time, time zone and RTC

* Store and send **UTC instants** (`occurred_at` with `+00:00`). Display and ring in the patient's
  `timezone` from the config (IANA name, e.g. `Asia/Kolkata`). On ESP32 use POSIX TZ strings
  (e.g. `IST-5:30`) mapped from the IANA name; the time zone only changes via a new config.
* Set the clock from SNTP when online; write it to the RTC. At boot without network, use the RTC
  (`time_source: "rtc"`). `server_time` in API responses can be used as a sanity check.
* If the RTC lost its time and there is no network: **time is invalid** — show "CLOCK NOT SET",
  do not ring, do not create events, report `time_valid: false` once online.
* The server rejects `occurred_at` more than 5 minutes in the future and events earlier than
  60 minutes before the dose time.

---

## 10. Config versioning, commands and revocation

* `config_version` increases whenever medicines or schedules change, or the patient's name,
  preferred name, time zone or language change.
* HTTPS: poll `GET /config` with `If-None-Match` (suggested every 60 s), or react to
  `config_changed: true` from `/heartbeat`.
* Firebase: the backend rewrites `config` and adds a `config_updated` command. Read `config`,
  then write `command_acks/{cmd_id}`.
* Commands: `config_updated` (re-read config), `sync_now` (run a full sync), `identify`
  (blink LED / sound so the caretaker can find the unit). Always ack.
* Keep the last good config; if a new one fails to parse, keep using the old one.
* **Revocation** (caretaker presses Revoke): the device token stops working immediately
  (`401 invalid_device_token` on every route), the Firebase registry entry becomes inactive, the
  device's Firebase sessions are revoked and its subtree is deleted. On `401 invalid_device_token`
  the firmware must delete its token, show "NOT PAIRED", keep any queued events for diagnostics,
  and offer re-pairing (`/register`). A revoked device can be re-paired (to the same or another patient).

---

## 11. Persistent storage on the ESP32-S3

**No microSD card is assumed** (it is not in the confirmed component list). Data that must survive
reboots and power loss:

| Data | Size | Suggested place |
|---|---|---|
| `device_token`, `device_id`, `device_uid` | < 200 B | NVS (encrypted NVS recommended) |
| last good config JSON | a few KB | LittleFS file (atomic: write temp file, then rename) |
| event queue | ~200 B per event | LittleFS append-only file, or NVS blobs |
| per-dose reminder state (rang / answered / snoozes) | small | LittleFS or NVS |
| family voice clips (Phase 5) | ≤ 480 044 B each, ≤ 6 clips = 2.75 MiB | LittleFS `/voice/<recording_id>.wav` |
| built-in fallback message | ≤ 480 044 B | LittleFS `/voice/builtin.wav` (flashed with the firmware image) |

Options on the ESP32-S3 internal flash: **NVS** (key-value, wear-levelled, small items),
**LittleFS** (power-loss-resilient file system on a flash partition), or FATFS with wear levelling.
The partition layout and sizes depend on the confirmed flash size of the module, which is
**not confirmed yet**. The voice-clip budget for each flash size is in §17.3. The simulator stores the same data as
files under `simulator/state/<device_uid>/`.

---

## 12. Error and rejection reference

HTTP errors (`error.code`):

| Code | HTTP | When / device action |
|---|---|---|
| `invalid_device_token` | 401 | Not paired / revoked → delete token, show NOT PAIRED, re-pair |
| `invalid_claim` | 401 | Wrong/used claim secret → `/register` again |
| `pairing_expired` | 410 | Code expired → `/register` again |
| `device_already_paired` | 409 | `/register` while paired → revoke in the app first |
| `registration_conflict` | 409 | Simultaneous first registrations → retry |
| `too_many_requests` | 429 | `/register` limit → wait `Retry-After` seconds |
| `realtime_not_enabled` | 503 | `/firebase-token` but server has no Firebase → use HTTPS transport |
| `realtime_unavailable` | 503 | Firebase unreachable → retry later / use HTTPS |
| `validation_error` | 422 | Malformed request (fix firmware) |
| `try_again` | 503 | Rare server-side collision → retry |

Event rejection reasons (`rejected[].reason` or `event_acks/{id}.reason`):
`invalid_event_id`, `device_cannot_report_taken_or_skipped`, `unknown_event_type`,
`timestamp_needs_timezone`, `occurred_in_future`, `invalid_time_source`, `invalid_dose_key`,
`dose_not_for_this_patient`, `before_dose_time`, and (Firebase only) `malformed_event`.

---

## 13. Responsibilities

| Firmware (hardware developer) | Backend (this project) |
|---|---|
| Buttons, OLED, LED, I2S audio, RTC drivers and pin mapping | Patients, medicines, schedules, dose status (MongoDB) |
| Wi-Fi provisioning UI / method | Pairing, device tokens, revocation, audit log |
| SNTP + RTC timekeeping, time zone from config | Config generation and versioning |
| Local reminder engine from config rules | Event validation, idempotency, history |
| Persistent queue, retry, reconnect order | Missed-dose rule incl. offline awareness |
| HTTPS (TLS validation) and Firebase client | Firebase bridge, custom tokens, security rules |
| Never printing secrets; flash/NVS encryption decision | Never sending service-account material to anything |

---

## 14. Libraries (suggested, not mandated)

ESP-IDF or Arduino-ESP32: `esp_http_client`/`HTTPClient` + `esp_crt_bundle` (TLS),
`cJSON`/ArduinoJson (JSON), `esp_sntp` (time), `nvs_flash`, `esp_littlefs` (LittleFS),
`esp_timer`. Firebase: either the RTDB **REST API** with `?auth=<idToken>` (what the simulator
does; simplest) or a maintained ESP32 Firebase client library that supports custom-token sign-in.
Display, RTC and audio drivers depend on the chosen parts.

---

## 15. Testing with the simulator

The Python simulator implements this contract and is the reference client.
```
backend\.venv\Scripts\python simulator\ehm_device_sim.py                       # HTTPS transport
backend\.venv\Scripts\python simulator\ehm_device_sim.py --transport firebase  # Firebase transport
```
See `simulator/README.md`. Compare firmware traffic with the simulator's when in doubt.

---

## 16. Firmware acceptance checklist

- [ ] `device_uid` stable across reboots and firmware updates
- [ ] No service-account key, no shared secret, no token in firmware image or source repo
- [ ] Device token in protected persistent storage; never logged or displayed
- [ ] TLS certificate validation enabled (no "insecure" mode in production)
- [ ] Pairing: code on OLED, `/claim` polling, 410 → re-register, 409 handled
- [ ] Reminders computed from config rules; correct in the patient's time zone across midnight
- [ ] OK while ringing → `acknowledged`; LATER hold → `snoozed`; no press ×`max_repeats` → `no_response`
- [ ] The firmware has **no code path that sends `taken` or `skipped`**
- [ ] Every event persisted before sending; same `event_id` on retry; deleted only after confirmation
- [ ] Wi-Fi off for a day → all events delivered after reconnection, none duplicated
- [ ] Power cut during a write → queue file still readable (atomic writes)
- [ ] Reboot during a reminder → no repeated or lost reminder
- [ ] Clock invalid → no reminders/events, `time_valid: false`; recovers after SNTP
- [ ] `config_version` change picked up (HTTPS 304/200; Firebase `config_updated` acked)
- [ ] Revoke in the app → device shows NOT PAIRED within one sync; can be re-paired
- [ ] Firebase: reads/writes only under its own `devices/<device_id>`; status uses server timestamp
- [ ] Heartbeat reports `queue_len` after uploading; `time_valid`; `config_version`

---

## 17. Family voice clips (Phase 5)

### 17.1 Clip format
| Property | Value |
|---|---|
| Container | WAV (RIFF), 44-byte header, then the `data` chunk |
| Encoding | PCM, signed 16-bit little-endian |
| Channels / rate | mono, 16 000 Hz |
| Length | 1–15 s (silence trimmed by the server) |
| Size | 32 000 B per second + 44 B, so at most **480 044 B** |
| Per patient | at most **6** approved clips (server-enforced) |

The backend converts every upload to this format, so the firmware needs **no decoder**. Copy the
`data` samples to the I2S driver at 16 kHz mono, 16-bit. The I2S/amplifier pin mapping and
amplifier wiring are hardware decisions and are not specified here.

### 17.2 Download protocol (HTTPS only; Firebase carries only the manifest)
1. After every config update, compare `audio_manifest` with the local `/voice/` folder.
2. For each entry that is missing or has a different hash:
   `GET {path}` with `Authorization: Bearer <device_token>`. The response is `audio/wav` with header
   `X-Content-SHA256`.
3. Write to `/voice/<id>.tmp`, check `size_bytes` and SHA-256, then rename to `/voice/<id>.wav`.
   On mismatch, delete the temp file and retry on the next sync.
4. Delete clips that are not in the manifest.
5. Send the verified ids in the next heartbeat as `cached_recording_ids`.
6. A device can download only clips in **its own patient's** manifest (others → 404). A revoked
   token → 401.

Before downloading, check free space: skip the clip and retry later if it does not fit. Never
delete the built-in clip.

### 17.3 Flash budget (verified against the official partition tables)
Source: `espressif/arduino-esp32` `tools/partitions/*.csv` (master), read on 2026-12-07.

| Flash size | Partition table | File-system partition | Fits 6 clips (2.75 MiB) + config/queue? |
|---|---|---|---|
| 4 MB | `default.csv` | 1.3125 MiB (spiffs slot) | **No.** About 2 clips at most |
| 8 MB | `default_8MB.csv` | 1.5 MiB | **No.** About 3 clips. A custom table is needed (e.g. one 3 MiB app + ~4.5 MiB LittleFS, no OTA) |
| 16 MB | `default_16MB.csv` | 3.375 MiB | **Yes, but tight** (~0.6 MiB left before file-system overhead) |
| 16 MB | `large_spiffs_16MB.csv` | 6.875 MiB | Yes, with room (4.5 MiB app slots) |
| 16 MB | `app3M_fat9M_16MB.csv` | 9.875 MiB (FAT) | Yes, with room (3 MiB app slots) |

The partition labelled `spiffs` can be formatted as LittleFS (the Arduino LittleFS library uses it).
**Action for the hardware teammate:** confirm the exact module code (e.g. ESP32-S3-WROOM-1-N16R8 or N8R2).
The 6-clip limit assumes **16 MB flash**. On 8 MB, use a custom partition table or lower
`VOICE_MAX_APPROVED_PER_PATIENT` in the backend `.env` (3 fits the default 8 MB table).

### 17.4 Playback priority at reminder time
1. The schedule's `voice_recording_id` clip, if cached and its hash matches.
2. Otherwise the `default_recording_id` clip, if cached.
3. Otherwise the built-in message flashed with the firmware.

The chime plays first. Repeats (every `repeat_every_min`) replay the same message. No network
is needed at reminder time.

### 17.5 What has been tested
* **Simulator-tested** (automated, real backend): download, size/hash verification, atomic save,
  survival across a simulated reboot with Wi-Fi off, playback priority, WAV format check,
  deletion when the clip leaves the manifest, `cached_recording_ids` in the heartbeat.
* **Not tested:** real ESP32-S3 firmware, LittleFS writes on flash, I2S output, amplifier/speaker
  audio quality or loudness. These need the hardware.
