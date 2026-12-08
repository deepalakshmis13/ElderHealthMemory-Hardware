# Elder Health Memory

Medicine reminders in a familiar voice, with a care team (caretaker, family
guardians, patient) that stays informed. Architecture: *Elder Health Memory —
Architecture & Design Spec (v0.1)*, summarised in [docs/PHASE1.md](docs/PHASE1.md).

**Current status: Phases 7 (prescription OCR suggestions), 5 (family voice reminders, simulator-tested), 8 (wellbeing and voice journal) and 6 (in-app alerts and guardian view) are implemented and awaiting manual testing. All phases of the approved MVP plan are implemented; email/SMS/push delivery and device firmware are not.**
- Phase 1 ([docs/PHASE1.md](docs/PHASE1.md)): accounts, sign-in, the three roles, protected routes.
- Phase 2 ([docs/PHASE2.md](docs/PHASE2.md)): patient profiles, caretaker dashboard, guardian
  invitations, linking a patient's own account, and guardian and patient views.
- Phase 3 ([docs/PHASE3.md](docs/PHASE3.md)): medicines, schedules (time-zone aware), dose
  tracking (taken / skipped / missed, always marked as *reported*), dose history and in-app
  missed-dose alerts.
- Phase 4 ([docs/PHASE4.md](docs/PHASE4.md)): device pairing / revocation, HTTPS device API,
  optional Firebase Realtime Database transport, Python ESP32 simulator, caretaker Devices page.
  Firmware developers: [docs/HARDWARE_INTEGRATION_GUIDE.md](docs/HARDWARE_INTEGRATION_GUIDE.md).

- Phase 7 ([docs/PHASE7.md](docs/PHASE7.md)): prescription upload, CRNN medicine-name
  *suggestions* from caretaker-selected crops, caretaker-confirmed medication creation.
  Model report: [ml/MODEL_REPORT.md](ml/MODEL_REPORT.md).
- Phase 5 ([docs/PHASE5.md](docs/PHASE5.md)): family voice messages (browser recorder, caretaker
  approval, per-medicine assignment), device clip download + offline playback in the simulator.
- Phase 8 ([docs/PHASE8.md](docs/PHASE8.md)): mood check-ins, typed/spoken journal with optional browser
  speech-to-text, breathing exercises, kind messages, help request, caretaker wellbeing trends and
  rule-based prompts for attention (not a diagnosis).
- Phase 6 ([docs/PHASE6.md](docs/PHASE6.md)): in-app alert centre (missed doses, low adherence, device
  offline/clock/battery, wellbeing prompts, urgent help requests), unread badge, read / acknowledge /
  resolve / dismiss, guardian alerts by permission. In-app only: no email, SMS or push yet.

Not built: device firmware, and email/SMS/push delivery of alerts.

```
ElderHealthMemory/
├─ backend/    FastAPI + MongoDB (Beanie) API, Python 3.11
├─ frontend/   React 18 + Vite + Tailwind + React Router + TanStack Query
├─ simulator/  Python ESP32-S3 device simulator (Phase 4)
├─ ml/         CRNN weight export, parity check and model report (Phase 7)
├─ firebase/   Realtime Database security rules + emulator config (no credentials)
├─ scripts/    helper scripts (local MongoDB)
└─ docs/       phase documentation
```

## Requirements (Windows)

| Tool | Version used | Check |
|---|---|---|
| Python | **3.11** | `py -3.11 --version` |
| Node.js | 22 LTS (npm 10) | `node --version` |
| MongoDB | Atlas cluster **or** local MongoDB Community 7+ | — |

Install Python 3.11 if missing: `winget install Python.Python.3.11 --scope user`

## 1. Database

**Option A: MongoDB Atlas (the architecture's choice).** Create a free M0 cluster,
add a database user and allow your IP under *Network Access*, then copy the
`mongodb+srv://...` connection string into `MONGODB_URI` in `backend\.env` (step 2).

**Option B: Local MongoDB for development.** If the Windows "MongoDB" service runs,
nothing else is needed. If it doesn't start, run this in its own terminal:

```powershell
.\scripts\start-mongodb-local.ps1
```

This keeps its data in `.localdb\` (git-ignored). If PowerShell refuses to run scripts:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

## 2. Backend (first time)

```powershell
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
copy .env.example .env
# Generate a secret and paste it into JWT_SECRET in .env:
.\.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(48))"
# Edit .env: set MONGODB_URI (Atlas or local) and JWT_SECRET
```

The backend refuses to start if `JWT_SECRET` is missing, shorter than 32
characters, or still the placeholder.

Run it:

```powershell
cd backend
.\.venv\Scripts\python -m uvicorn app.main:app --reload --port 8000
```

- Health check: http://127.0.0.1:8000/api/health → `{"status":"ok","database":"up"}`
- Interactive API docs (development only): http://127.0.0.1:8000/docs

## 3. Frontend (first time)

```powershell
cd frontend
npm install
copy .env.example .env
npm run dev
```

Open **http://localhost:5173**. The dev server forwards `/api` to the backend on
port 8000, so the backend must be running.

## 4. Tests

```powershell
# Backend (needs MongoDB running; uses a separate "ehm_test" database that is dropped after each test)
cd backend
.\.venv\Scripts\python -m pytest -v

# Frontend
cd frontend
npm test

# Device simulator (from the project root; starts its own backend on port 8002)
backend\.venv\Scripts\python -m pytest -c simulator\pytest.ini simulator	ests -v
```

Firebase emulator tests skip themselves unless the emulators run (see [docs/FIREBASE_SETUP.md](docs/FIREBASE_SETUP.md)).

To run the backend tests against a different MongoDB server:
`$env:TEST_MONGODB_URI = "mongodb://..."` (never a production database).

## Using the app (Phase 2): linking a care team

Everyone first registers their own account at http://localhost:5173/register with the
right role. Invitations are bound to an existing account, so the guardian or patient
**must register before being invited**.

1. **Caretaker** signs in → **+ Add patient** → fills in the profile → **Save patient**.
2. On the patient's page → **Invite someone** → enter the guardian's registered email,
   relationship and what they may do → **Create invitation**.
3. No email service is configured, so **no email is sent**. The app shows a one-time
   link (`http://localhost:5173/invite#token=...`). Copy it and send it yourself,
   e.g. by WhatsApp. If it's lost, revoke the invitation and create a new one.
4. **Guardian** opens the link and signs in if asked (the link survives sign-in) →
   **Accept invitation**. Or they can simply sign in: the invitation also appears on
   their dashboard under *Invitations waiting for you* → **Accept**.
5. The patient now appears on the guardian's dashboard. The caretaker sees the guardian
   under *Care team* and the invitation as *accepted*.

**Linking the patient's own account:** the patient registers as **Patient**. The caretaker
chooses *“…’s own patient account”* in **Invite someone** and enters that email. The patient
accepts the same way and then sees their own details on their home page (read-only).

Invitations expire after 7 days (`INVITATION_EXPIRY_DAYS`) and work only once, only for the
invited account. Caretakers can revoke pending invitations, change a guardian's access, or
remove a guardian or patient link at any time. All of these actions are recorded in
`audit_logs`.

## Using the app (Phase 3): medicines and doses

1. **Caretaker** → open a patient → **Open medicines** → **+ Add medicine**. Enter the
   details exactly as prescribed (the app never suggests or changes doses).
2. On the medicine → **+ Add times** → choose times (in the patient's time zone) and days.
3. Today's doses appear under **Today**. When a dose is due (from 60 minutes before), the
   caretaker can **Mark taken** / **Mark skipped**; the linked patient sees **I took it**,
   **Skip this dose**, **Remind me in 10 min** and **I saw this reminder** on their home page.
4. A dose with nothing recorded 60 minutes after its time (configurable per schedule)
   becomes **Missed** and raises an in-app alert on the caretaker's dashboard (and for
   guardians allowed to receive alerts).
5. **Discontinue** stops future doses but keeps the medicine and all dose history.

Guardians see medicines (`view_medications`) and doses / history (`view_adherence`) read-only.
Details and the API: [docs/PHASE3.md](docs/PHASE3.md).

## Using the app (Phase 4): reminder devices

1. Start the simulator (or a real device): `backend\.venv\Scripts\python simulator\ehm_device_sim.py`.
   It shows a 6-digit pairing code.
2. **Caretaker** → dashboard → **Devices** → choose the patient, enter the code → **Pair device**.
3. The Devices page shows each device's patient, online/offline, last seen, battery, events
   waiting and sync status. **Revoke** stops the device immediately (history is kept).
4. A button press on the device is recorded as *Reminder seen* — never as *taken*. While the
   device is offline, an overdue dose shows *Unknown – device offline* instead of *Missed*.

Firebase is optional (`FIREBASE_ENABLED`); setup: [docs/FIREBASE_SETUP.md](docs/FIREBASE_SETUP.md).

## Configuration and secrets

- `backend/.env` holds the secrets (`MONGODB_URI`, `JWT_SECRET`). It is git-ignored. Only
  `backend/.env.example` (with placeholders) is tracked.
- The Firebase service-account JSON (Phase 4, optional) lives **outside** the project folder;
  `backend/.env` only holds its path. The backend refuses a key file inside the project.
- `frontend/.env` holds **public** settings only. Anything starting with `VITE_` is
  bundled into browser code, so never put secrets there.
- For production, set `APP_ENV=production`, `COOKIE_SECURE=true`, a real
  `CORS_ORIGINS`, and (if frontend and backend are on different sites)
  `COOKIE_SAMESITE=none`. In production the backend refuses to start without `COOKIE_SECURE=true`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Backend exits with `ServerSelectionTimeoutError` | MongoDB isn't reachable. Start it (step 1) or check the Atlas URI and IP allow-list |
| Backend exits with a `jwt_secret` validation error | Put a real 48+ character secret in `backend\.env` |
| Browser shows "Cannot reach the server" | Backend isn't running on port 8000 |
| Windows "MongoDB" service stops with error 1067 | Use `scripts\start-mongodb-local.ps1` (see Option B) |
| `npm run dev` says port 5173 is in use | Another dev server is running. Close it |
