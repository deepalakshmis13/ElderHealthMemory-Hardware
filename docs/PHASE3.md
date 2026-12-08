# Phase 3: Medication management and scheduling

Scope (from the approved spec, Phase 3): manual medication entry, schedules, dose records,
app-recorded taken / skipped, adherence history, in-app missed-dose alert.
Not in this phase: OCR, CRNN, AI recommendations, voice, ESP32 firmware or device sync,
push/email notifications, wellbeing, deployment.

Decisions confirmed with the product owner before building:
- **In-app missed-dose alerts: yes** (spec done-test), no push/email.
- **Who records doses:** managing caretaker (caregiver-reported) and the linked patient
  account (self-reported). Guardians are read-only.

## Safety rules (enforced on the server)

- Nothing is inferred or suggested: every medicine field is entered by a caretaker; optional
  fields stay empty if not entered. No dosage is ever calculated or changed automatically.
- **Acknowledged ≠ taken.** "I saw this reminder" sets the status `acknowledged`, which can
  only move to `taken` or `skipped` by an explicit report. It is never turned into `taken`.
- **Taken is a report**, not verified ingestion: each event stores `report_kind`
  (`self_reported` / `caregiver_reported` / `system`), the actor and the time. The UI says
  "Reported taken".
- Medicines are **never deleted**. Discontinuing keeps the record and all dose history and
  only removes future doses nobody has touched.
- Edits never rewrite history: each dose stores a snapshot of the medicine name, strength,
  amount and instructions at generation time. Editing a medicine or schedule, or changing the
  patient's time zone, regenerates only future untouched doses.
- Every medication and schedule change is written to `audit_logs`; every dose event to the
  append-only `adherence_events`.

## Roles

| Action | Caretaker (manage) | Guardian | Patient (own account) |
|---|---|---|---|
| View medicines and schedules | ✔ | with `view_medications` | ✔ (own) |
| View doses / history | ✔ | with `view_adherence` (medicine names hidden without `view_medications`) | ✔ (own) |
| Add / edit / discontinue medicines, schedules | ✔ | ✘ | ✘ |
| Mark taken / skipped | ✔ (caregiver-reported) | ✘ | ✔ (self-reported) |
| Acknowledge / snooze a reminder | ✘ | ✘ | ✔ |
| Missed-dose alerts | ✔ | with `receive_alerts` | ✘ |

All records are addressed under `/patients/{patient_id}/…`. The server checks the caller's
membership for that patient **and** that the record belongs to it. A record ID from another
patient returns 404, and a patient you can't access returns 403 (the same response as for a
patient that doesn't exist).

## Data (new MongoDB collections; no existing data changed)

- `medications`: patient_id, name, strength, form, dose_amount, dose_unit, route,
  instructions, notes, start_date, end_date, status (`active`/`discontinued`),
  discontinued_at/by/reason, source (`manual`), created/updated by and at.
  Index: (patient_id, status).
- `schedules`: patient_id, medication_id, times (`HH:MM`, patient's time zone),
  days_of_week (0 = Mon … 6 = Sun), start_date, end_date, grace_minutes (default 60),
  status (`active`/`paused`), generated_until (watermark).
- `dose_records`: one per planned dose. `dose_key` = `<schedule_id>|<local date>|<HH:MM>` is
  **unique**, so duplicates cannot be created. Also stores local_date, local_time, timezone,
  scheduled_at (UTC), missed_after, the medicine snapshot, status, snooze_count and resolved_at.
- `adherence_events`: append-only. event_id (unique), dose_id, type, status_before/after,
  occurred_at, received_at, source (`app`/`system`; `device` reserved), report_kind,
  actor_user_id, actor_role, note, sync_status, device_id, config_version and time_source.
- `alerts`: in-app alerts. dedupe_key is unique (one per missed dose); acknowledged_by is
  per user.
- `patients.config_version` is incremented on every medication or schedule change, ready for
  device sync in Phase 4.

### Dose statuses

`scheduled → triggered* → snoozed → acknowledged → taken | skipped`, and `missed` when
nothing is recorded within the grace window. A late report can still turn `missed` into
`taken` or `skipped`. `taken` and `skipped` are final. `*triggered` comes from the device
(Phase 4).

**Sync pending / synced:** following the spec, these are a state of an *event*, not of a
dose. Each event has `sync_status`, `occurred_at` and `received_at`. Events from the app and
the system are `synced` when they arrive. `pending` exists only in a device's offline queue
(Phase 4).

### Generation and the missed rule

- No new dependency. An asyncio task in the API process (`app/services/dose_job.py`, every
  60 s; `DOSE_JOB_ENABLED`, `DOSE_JOB_INTERVAL_SECONDS`) does two things:
  - it generates doses 48 h ahead; the `generated_until` watermark lets it catch up after
    downtime;
  - it marks doses `missed` when they had no response by `scheduled_at + grace`, writing a
    system event and an alert.
- Reading doses also refreshes that patient first, so pages are correct even between job
  runs. Every step is idempotent: unique keys plus conditional updates.
- Times are local wall-clock times converted to UTC with `zoneinfo`. Daylight-saving times
  that don't exist land just after the gap; ambiguous times use the first occurrence.
- Doses are generated only from the moment a schedule is created. Nothing is back-filled,
  so a new schedule never produces instant "missed" doses.
- Taken / skipped can be recorded from 60 minutes before the dose time. Snooze is limited
  to 2 times, 10 minutes each.

## API (all under `/api`, Bearer token)

| Method | Path | Who |
|---|---|---|
| GET | `/patients/{pid}/medications?status=active\|discontinued` | view_medications |
| POST | `/patients/{pid}/medications` | manage |
| GET / PATCH | `/patients/{pid}/medications/{mid}` | view / manage |
| POST | `/patients/{pid}/medications/{mid}/discontinue` `{reason?}` | manage |
| GET | `/patients/{pid}/schedules?medication_id=` | view_medications |
| POST | `/patients/{pid}/schedules` | manage |
| PATCH | `/patients/{pid}/schedules/{sid}` (edit, `status: paused/active`) | manage |
| GET | `/patients/{pid}/doses?from=YYYY-MM-DD&to=YYYY-MM-DD` (default today, max 92 days) | view_adherence |
| GET | `/patients/{pid}/doses/upcoming?limit=` | view_adherence |
| GET | `/patients/{pid}/doses/{dose_id}/events` | view_adherence |
| POST | `/patients/{pid}/doses/{dose_id}/events` `{type: taken\|skipped\|acknowledged\|snoozed, note?, event_id?}` | see Roles |
| GET | `/alerts?include_acknowledged=` | caretaker / guardian with receive_alerts |
| POST | `/alerts/{id}/acknowledge` | same |

Errors use the standard format. Codes include `duplicate_medication`, `duplicate_dose_time`,
`medication_discontinued`, `invalid_transition`, `dose_not_due`, `snooze_limit`,
`dose_changed` and `event_id_reused`. Each dose in a response includes `allowed_actions`
for the current viewer.

## Frontend

- Caretaker:
  - Patient page → **Medicines** (`/caretaker/patients/:id/medications`): patient switcher,
    today's doses with Mark taken / skipped, current and discontinued medicines, add / edit /
    discontinue, add / edit / pause / resume schedules, and dose history with a date range.
  - Dashboard: missed-dose alerts.
- Patient home: today's medicines with large buttons (*I took it*, *Skip this dose*,
  *Remind me in 10 min*, *I saw this reminder*), coming-up doses, and the medicine list
  (read-only).
- Guardian: today's doses, medicines and history, read-only, shown according to permissions.
  Dashboard alerts.

## Tests

- Backend:
  - `tests/test_medications.py` (37): create / edit / discontinue, validation, duplicates,
    schedules, roles, cross-patient access.
  - `tests/test_doses.py` (23): time zones and DST, generation with multiple times and
    weekdays, no duplicates, date ranges, time-zone change, the missed rule and alerts,
    transitions, idempotent and concurrent events, roles.
- Frontend: `src/pages/medications.test.jsx` (17).
- Totals: backend 154, frontend 71.

## Known limitations

- The background job runs inside the API process. With several API workers each runs it
  (safe, because idempotent, but redundant); a dedicated worker can come later.
- The history date picker defaults to the browser's dates; the server uses the patient's
  time zone for "today".
- Alerts are in-app only; the dashboard polls every 60 s. Push and email are Phase 6.
- The "device offline → unknown" missed rule from the spec needs devices (Phase 4). For now,
  all unanswered doses past grace become missed.
- Medication lookup / autocomplete is intentionally absent (no invented data).
