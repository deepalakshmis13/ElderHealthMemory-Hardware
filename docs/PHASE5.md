# Phase 5: Family voice reminders

A caretaker or an authorised guardian records a short message in the browser. Guardian messages
wait for the caretaker's approval. The caretaker assigns an approved message to a medicine time
(or sets a default). The reminder device downloads it over authenticated HTTPS, keeps it in its
own flash, and plays it at reminder time, also offline.

**Tested in the simulator only. Not tested on real hardware.** Firmware, flash writes, I2S output
and speaker sound have not been built or tested. See "Tested vs not tested" below.

## Audio format and limits

| | |
|---|---|
| Device clip | WAV, PCM signed 16-bit LE, mono, 16 000 Hz (`wav_pcm_s16le_mono_16000`) |
| Length | 1–15 s after silence trimming (longer is refused, never cut) |
| Size | 32 000 B/s + 44 B header, so ≤ 480 044 B per clip |
| Per patient | ≤ 6 approved clips (`VOICE_MAX_APPROVED_PER_PATIENT`), ≤ 10 waiting for approval |
| Upload | ≤ 4 MB (`VOICE_UPLOAD_MAX_MB`), PCM WAV only (8/16/24/32-bit int or 32-bit float, mono/stereo, 8–48 kHz) |

**No ffmpeg.** The browser recorder (Web Audio API) produces 16-bit PCM WAV itself. The server
(`app/services/audio.py`, NumPy only) downmixes, low-pass filters and resamples to 16 kHz, trims
silence, normalises peak level (gain capped) and adds 10 ms fades. Compressed uploads (WebM, MP3,
AAC) are refused with a clear message.

### Flash budget (verified, not assumed)
Checked against the official `espressif/arduino-esp32` partition tables. Full table:
`docs/HARDWARE_INTEGRATION_GUIDE.md` §17.3.

* 6 clips need **2.75 MiB**. The default **16 MB** layout has a 3.375 MiB file system: it fits, but tightly.
  `large_spiffs_16MB` (6.875 MiB) or `app3M_fat9M_16MB` (9.875 MiB) give room.
* The default **8 MB** layout has only 1.5 MiB (about 3 clips). Either use a custom partition table or set
  `VOICE_MAX_APPROVED_PER_PATIENT=3`.
* **The exact ESP32-S3 module (flash size) is still unconfirmed.** The hardware teammate must
  confirm it. No GPIO or pin assignments are specified anywhere in Phase 5.

## Who can do what (enforced on the server)

| Action | Caretaker (`manage`) | Guardian with `record_voice` | Guardian without | Patient account |
|---|---|---|---|---|
| Record / upload | ✓ (approved immediately) | ✓ (waits for approval) | 403 | 403 |
| List / listen | all messages | own messages only | 403 | 403 |
| Approve / reject | ✓ | 403 | 403 | 403 |
| Assign to medicine time / set default | ✓ | 403 | 403 | 403 |
| Delete | any | own only (others' → 404) | 403 | 403 |

Only **approved** clips can be assigned. A device can download only clips in its own patient's
manifest: clips that are pending, rejected, unassigned or belong to another patient → 404.
Files live in private storage (`backend/storage/patients/<pid>/voice/<id>/original.wav` and
`device.wav`) and are served only through permission-checked endpoints with `Cache-Control: no-store`.

## API

User side (`/api/patients/{pid}/…`, user JWT):

| Method | Path | |
|---|---|---|
| POST | `/voice-recordings` (multipart `title`, `file`) | upload → 201 |
| GET | `/voice-recordings` | list (caretaker: all; guardian: own) |
| GET | `/voice-recordings/limits` | max length/count, approved count, device format |
| GET | `/voice-recordings/{vid}/audio` | listen (device-format WAV) |
| POST | `/voice-recordings/{vid}/approve` · `/reject` (`{reason}`) | caretaker |
| DELETE | `/voice-recordings/{vid}` | unassigns everywhere, removes files, device drops it on next sync |
| PUT | `/voice-default` (`{recording_id \| null}`) | default clip |
| PUT | `/schedules/{sid}/voice` (`{recording_id \| null}`) | clip for one medicine time |

Device side (device token):

| Method | Path | |
|---|---|---|
| GET | `/api/device/v1/config` | now includes `schedules[].voice_recording_id`, `audio_manifest[]`, `default_recording_id` |
| GET | `/api/device/v1/audio/{recording_id}` | the clip (`audio/wav`, `X-Content-SHA256`) |
| POST | `/api/device/v1/heartbeat` | `cached_recording_ids` (already in Phase 4) now drives "On the device" in the app |

Assigning, changing the default, or deleting an approved clip bumps the patient's `config_version`. Devices
then fetch the new config (HTTPS 304/200, or Firebase `config_updated`). Clips themselves always come over HTTPS.

Changed: `ScheduleOut` gained `voice_recording_id`. `Schedule` gained `voice_recording_id`.
`DeviceConfig` gained `default_recording_id`. All are additive.

## Database
* New collection `voice_recordings`: patient, creator and role, title, status (`pending_approval` / `approved` /
  `rejected` / `deleted`), `is_default`, device format, size, SHA-256, duration, storage keys, original
  size/rate/channels, approval/rejection/deletion who and when. Indexes: (patient_id, status), (patient_id, created_at).
* `schedules.voice_recording_id` (optional).

## Frontend
* Caretaker: Patient → **Voice reminders** (`/caretaker/patients/:id/voice`). From here you can:
  * record (live timer, auto-stop at 15 s, preview, record again, discard; or upload a .wav)
  * see each message's status, "On the device ✓", and listen to it
  * approve, reject (with a reason), make default, or delete
  * choose "which message plays for each medicine time"
* Guardian: Patient → **Record a voice message** (shown only with `record_voice`). Guardians record and see
  their own messages and their status (and the rejection reason), and can delete their own.
* Suggested warm phrases are shown. Microphone-blocked and unsupported-browser errors are explained, with a WAV-upload fallback.

## Simulator
* `sync()` downloads missing or changed clips after each config update (both transports; clips over HTTPS).
  It verifies size and SHA-256, writes atomically to `state/<uid>/voice/<id>.wav`, deletes unlisted clips,
  and reports `cached_recording_ids`.
* At reminder time: chime, then the schedule clip, then the default clip, then the built-in message.
  The clip's WAV format is checked before "playing". A corrupt or wrong-format clip is dropped and fetched again.
* Optional `storage_capacity_kb` skips clips that do not fit.

## Tested vs not tested
| Behaviour | Status |
|---|---|
| Upload, conversion, limits, permissions, approval, assignment, manifest, device download, deletion | **Automated backend tests** (15) |
| Download, hash check, cache across reboot with Wi-Fi off, playback priority, removal on delete | **Simulator tests against a real backend** (3 new) + `scripts/e2e_phase5.py` against the running dev server |
| Browser recording UI | **Frontend tests with a mocked microphone** (6). Not yet tried with a real microphone by me |
| ESP32-S3 firmware download/LittleFS/I2S playback, loudness, speaker quality | **Not implemented / not tested.** Needs the hardware |

## Files
Created:
`backend/app/services/audio.py`, `backend/app/models/voice.py`, `backend/app/schemas/voice.py`,
`backend/app/services/voice_service.py`, `backend/app/routers/voice.py`, `backend/tests/test_voice.py`,
`frontend/src/api/voice.js`, `frontend/src/components/voice/wav.js`, `frontend/src/components/voice/VoiceRecorder.jsx`,
`frontend/src/pages/shared/VoiceReminders.jsx`, `frontend/src/pages/voice.test.jsx`, `scripts/e2e_phase5.py`, `docs/PHASE5.md`.

Modified:
`backend/app/config.py`, `backend/.env.example`, `backend/app/main.py`, `backend/app/models/__init__.py`,
`backend/app/models/schedule.py`, `backend/app/schemas/medications.py`, `backend/app/schemas/devices.py`,
`backend/app/services/device_service.py` (config manifest), `backend/app/routers/devices.py` (audio download),
`simulator/ehm_sim/{device,storage,net,hardware,schedule}.py`, `simulator/tests/test_simulator.py`
(the peripheral test now expects chime → message; test backend uses a temporary storage folder),
`frontend/src/routes.jsx`, `frontend/src/pages/caretaker/PatientDetail.jsx`, `frontend/src/pages/guardian/PatientView.jsx`,
`docs/HARDWARE_INTEGRATION_GUIDE.md` (config fields, heartbeat, §11 storage, new §17), `README.md`.

## Manual test
1. As the caretaker: Patient → **Open voice reminders** → **● Start recording** (allow the microphone), speak,
   **Stop**, listen, add a title → **Save message**. It shows *Approved*.
2. Under "Which message plays for each medicine time", choose the message for a medicine.
3. As a guardian (with "Record voice reminders"): Patient → **Record a voice message** → record and save.
   It shows *Waiting for approval*. As the caretaker: **Listen**, then **Approve** (or **Reject** with a reason).
4. Device (simulator): `backend\.venv\Scripts\python simulator\ehm_device_sim.py` → pair → `7` (sync now). The clip downloads and
   the app shows **On the device ✓** (refresh the page). Press `6` (Wi-Fi off), then `r` (ring next due dose; needs a dose within the hour). The log shows
   `[I2S audio] play voice:<id> (… s, 16 kHz 16-bit mono)`.

Microphone recording needs `http://localhost` or HTTPS. Browsers block the microphone on plain-HTTP LAN addresses.

## Deferred
* Firmware implementation (download, LittleFS, I2S) and hardware testing.
* A real built-in fallback WAV (the simulator models it as `builtin:reminder`).
* Cloud storage (S3/R2) for production. A retention policy for originals.
* Guardians assigning clips (the spec allows it; the MVP keeps assignment with the caretaker).
