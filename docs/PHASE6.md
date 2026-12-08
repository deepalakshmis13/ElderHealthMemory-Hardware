# Phase 6: Alerts and guardian view

One alert centre for caretakers and guardians, a 🔔 **Alerts** button with the unread count in
the header, and a dashboard panel that puts urgent alerts first.

## What works locally, and what needs external services

| Works locally (tested) | Not built (needs an external service) |
|---|---|
| In-app alerts for all types below, created by the server's own background job (no extra service) | **Email** alerts (needs an SMTP / email provider) |
| Unread counts and the header badge, refreshed every 60 seconds while the app is open | **SMS** (needs an SMS gateway, e.g. Twilio or an Indian DLT-registered provider) |
| Read / acknowledge / resolve / dismiss, audit log | **Push notifications** to phones or browsers when the app is closed (needs FCM / Web Push and a service worker) |
| Duplicate prevention; automatic resolution of device and adherence alerts | Phone calls / escalation to the next contact |
| Works without Firebase | Firebase is only used for the reminder device (Phase 4); alerts do **not** use it |

The app says this in plain words ("Alerts appear in this app only. Nothing is sent by email, SMS
or phone notification yet."). **A caretaker who does not open the app will not know about an alert,
including a help request.** The patient's help screen therefore shows the phone numbers to call
(112, Tele-MANAS 14416, Elderline 14567).

## Alert types

| Type | Raised when | Severity | Closes |
|---|---|---|---|
| `missed_dose` | A dose had no answer within its grace window (Phase 3 rule) | Needs attention | Caretaker resolves or dismisses |
| `low_adherence` | Fewer than 70 % of the doses decided in the last 7 days were taken, out of at least 4 | Needs attention | Automatically at 80 % or above, or by the caretaker |
| `device_offline` | A paired device that has connected before has not reported for 15 minutes (`DEVICE_OFFLINE_MINUTES`) | Needs attention | Automatically when it reports again |
| `device_clock` | The device reports that its clock is not set | Needs attention | Automatically |
| `device_battery` | The device **reports** a battery level of 15 % or below (only if it reports one; no hardware change) | For information | Automatically at 25 % or above |
| `wellbeing` | A Phase 8 prompt (W1 low moods, W2 quiet, W3 missed doses) | Needs attention | Caretaker; stays in step with the wellbeing page |
| `help_request` | The patient pressed "I need to talk to someone" | **Urgent** | Caretaker **resolves** it; it **cannot be dismissed** |

Thresholds are in `.env` (`ALERT_*`, see `backend/.env.example`). The rules run in the same
in-process background job as the dose checks (every `DOSE_JOB_INTERVAL_SECONDS`, default 60 s).

## Duplicates
* **One alert per event:** a unique `dedupe_key`. For example, one alert per missed dose, and one per wellbeing prompt.
* **One unresolved alert per ongoing condition:** a unique `active_key` while the alert is open or acknowledged,
  for example `device_offline|<device>` or `low_adherence|<patient>`. Running the job again does not add
  another. After the alert is resolved or dismissed, the same condition can raise a new one.
* Help requests are each their own alert. Every press counts.

## Who sees what (enforced on the server)

| Alert | Managing caretaker | Guardian |
|---|---|---|
| Missed dose | ✓ with medicine name | needs `receive_alerts`; medicine name only with `view_medications` |
| Low adherence | ✓ | `receive_alerts` **and** `view_adherence` |
| Device alerts | ✓ | never (device care is the caretaker's) |
| Wellbeing prompts, help requests | ✓, including the patient's help note and the prompt's evidence | `receive_alerts` **and** `view_mood`; a short generic message, **no notes and no evidence** |
| Resolution notes | ✓ | hidden |

* The patient's own account gets no alerts.
* **Journal text is never used in, or copied into, any alert.** Tests check this for private and shared entries.
* An alert you may not see returns **404**, so its existence is not revealed.

## Lifecycle

| Action | Who | Effect |
|---|---|---|
| **Mark as read** / **Mark all as read** | anyone who can see it | Per user: only your own unread count changes |
| **I'm handling it** (acknowledge) | managing caretaker | Shared: everyone sees "Being handled by <name>"; the alert stays current |
| **Mark resolved** (optional note) | managing caretaker | Closed. Resolving a wellbeing or help alert marks its wellbeing prompt reviewed |
| **Dismiss** (optional note) | managing caretaker, not for help requests | Closed as "not needed" |

* Acknowledge, resolve and dismiss are audited (`alert.acknowledged` / `alert.resolved` / `alert.dismissed`, with the note).
  Reads are not audited; there would be too many.
* If two people change the same alert at once, the second gets "Someone else changed this alert".
* The order is: urgent first, then unread, then newest.

## Changes to Phase 3 behaviour (intended)
* `POST /api/alerts/{id}/acknowledge` used to mean "hide it for me" (any viewer). It now means the caretaker's
  shared "I am handling it", and guardians get 403. "Hide for me" is now **Mark as read** (`POST /api/alerts/{id}/read`).
  Phase 3 "acknowledged" records count as read.
* `GET /api/alerts` lists **current** alerts (open + acknowledged) by default. Use `?status=closed` or `?status=all`.
* Existing alerts are given `status: open` once at startup (`migrate_legacy`). This was applied to the dev database.
* Two Phase 3 tests (one backend, one frontend) were updated to the new lifecycle.
* The dashboard panel's "Dismiss" button became **Mark as read** / **Mark resolved**, with a link to the alert centre.

## API (user JWT)

| Method | Path | |
|---|---|---|
| GET | `/api/alerts?status=active\|closed\|all&patient_id=` | Alerts for this user, messages reduced to their permissions, `actions` = what they may do |
| GET | `/api/alerts/summary` | `{unread, active, urgent_active}` for the badge |
| POST | `/api/alerts/{id}/read` · `/api/alerts/read-all` | Per user |
| POST | `/api/alerts/{id}/acknowledge` | Caretaker |
| POST | `/api/alerts/{id}/resolve` · `/dismiss` `{note?}` | Caretaker; 409 if already closed, or for dismissing a help request |

## Database
`alerts` gains:
* `status`, `active_key` (partial unique index), `read_by`
* acknowledged / resolved who and when, `resolution_note`
* `device_id`, `flag_id`, `facts` (numbers and labels only)

The existing unique `dedupe_key` index is kept. There are no new collections.

## Files
Created:
* Backend: `backend/app/schemas/alerts.py`, `backend/app/routers/alerts.py`, `backend/tests/test_alerts.py`
* Frontend:
  * `frontend/src/api/alerts.js`, `frontend/src/components/alerts/AlertCard.jsx`
  * `frontend/src/pages/shared/AlertsPage.jsx`, `frontend/src/pages/alerts.test.jsx`
* Scripts and docs: `scripts/e2e_phase6.py`, `docs/PHASE6.md`

Modified:
* `backend/app/models/alert.py`, `backend/app/services/alert_service.py` (rewritten around the Phase 3 code)
* `backend/app/routers/medications.py` (alert routes moved out), `backend/app/schemas/doses.py` (`AlertOut` moved)
* `backend/app/services/dose_job.py` (runs the alert rules), `backend/app/services/wellbeing_service.py`
  (prompts become alerts; help confirmation text)
* `backend/app/main.py` (router, startup migration), `backend/app/config.py`, `backend/.env.example`
* `backend/tests/test_doses.py` (one assertion block, see above)
* Frontend:
  * `frontend/src/api/medications.js` (re-export), `frontend/src/components/medications/AlertsPanel.jsx`
  * `frontend/src/layouts/AppLayout.jsx` (badge), `frontend/src/routes.jsx`
  * `frontend/src/pages/medications.test.jsx` (one test)
* `README.md`, `docs/PHASE8.md`

## Manual test
Run the backend with the background job on (the default `uvicorn app.main:app --reload`; `DOSE_JOB_ENABLED=true`).
1. **Help request:** as the patient → My wellbeing → **I need to talk to someone** → note → send. Within a minute, the
   caretaker's header shows 🔔 **Alerts** in red with the count. The dashboard shows "❗ 1 urgent". In **Alerts**, it is first,
   marked **Urgent**, with the note. There is no Dismiss button. **I'm handling it** → **Mark resolved** with a note. The
   wellbeing page shows the prompt as reviewed.
2. **Guardian permissions:** as the caretaker → Care team → **Edit access** for the guardian. With "Receive alerts" on and
   "See mood check-ins" off, the guardian does not get the help request. Turn on "See mood check-ins": they get a short
   message without the note. They only have **Mark as read**.
3. **Missed dose:** add a medicine time a few minutes from now with a short grace period and do not answer it. After the grace
   period plus up to a minute, a "Missed dose" alert appears for the caretaker, and for the guardian if "Receive alerts" is on.
   **Mark as read** changes only your own count.
4. **Device offline:** start the simulator (`simulator\ehm_device_sim.py`), pair it, then quit it. After 15 minutes (or set
   `DEVICE_OFFLINE_MINUTES=2` in `.env` and restart), a "Reminder device offline" alert appears for the caretaker only.
   Start the simulator again: within a minute the alert moves to **Resolved and dismissed** "(automatically)".
5. **Dismiss / read-all:** dismiss a missed-dose alert with a note. **Mark all as read**: the badge number disappears.
6. Check that the patient account has no Alerts button.

## Tests
* Backend: `tests/test_alerts.py`, 13 tests covering:
  * lifecycle, per-user read, role checks, 404 for others, audit
  * device offline (once, auto-resolve, re-raise), clock and battery, never-connected devices
  * low adherence (minimum doses, recovery)
  * help request (urgent, first, no dismiss, guardian generic message, flag sync), prompt review sync
  * journal text never in alerts, repeat-safety of the job, legacy migration
* Frontend: `src/pages/alerts.test.jsx`, 8 tests covering:
  * badge counts, no badge for the patient
  * urgent first with severity, patient, time and status; no Dismiss on help
  * acknowledge / resolve with note / dismiss / read / read-all, server error shown
  * closed tab, dashboard urgent highlight, guardian read-only
* End-to-end: `scripts/e2e_phase6.py` against the running server and its real background job, all checks passed.
  It covers missed doses, low adherence, wellbeing, help, permissions, lifecycle, device offline and back, journal privacy and audit.

## Deferred
* Email, SMS and push delivery, quiet hours, escalation if nobody acknowledges.
* Per-user alert preferences beyond the caretaker-set permissions.
* Live updates without the 60-second refresh (WebSocket or server-sent events).
