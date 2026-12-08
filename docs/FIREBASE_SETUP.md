# Firebase setup (Phase 4 real-time device transport)

Firebase is **optional**. With `FIREBASE_ENABLED=false` (the default) everything works over the
HTTPS device API. Firebase adds real-time delivery of config changes and caretaker commands.
MongoDB stays the source of truth; Firebase never replaces the FastAPI backend.

> Status: the Firebase integration has been tested against an in-memory store, and test suites
> exist for the Firebase Emulator Suite. **It has not been tested against a real Firebase
> project.** Do the steps below, then run the checks in §5 before relying on it.

## 1. Firebase Console (you do this — nothing here can be done for you)

1. **Create a project** at https://console.firebase.google.com (Google Analytics not needed).
   Note the **Project ID**.
2. **Realtime Database** → *Create database* → choose a location → start in **locked mode**.
   Note the database URL shown at the top of the *Data* tab
   (e.g. `https://<project-id>-default-rtdb.<region>.firebasedatabase.app`).
3. **Authentication** → *Get started*. No sign-in provider needs to be enabled: devices use
   **custom tokens** minted by the backend, which work without enabling a provider.
4. **Project settings → General** → under *Your apps* add a **Web app** (no hosting) and copy its
   **Web API key** (`apiKey`). This key is a public identifier, not a secret; the security rules
   protect the data.
5. **Project settings → Service accounts** → *Generate new private key*. A JSON file downloads.
   * Save it **outside** the project folder, e.g. `C:\secrets\ehm-firebase-admin.json`
     (the backend refuses a credentials file located inside `D:\ElderHealthMemory`).
   * Never commit it, email it, paste it into chat, put it in the frontend, simulator, firmware or
     the hardware handover documents. Only the backend server reads it.
   * Restrict the file to your Windows user (right-click → Properties → Security).
6. **Deploy the security rules** (from `firebase/database.rules.json`), either:
   * Console: *Realtime Database → Rules* → paste the file's content → *Publish*; or
   * CLI (from `D:\ElderHealthMemory\firebase`):
     ```
     npx firebase-tools login
     npx firebase-tools deploy --only database --project <your-project-id>
     ```

## 2. Backend configuration (`backend\.env`, never committed)

```
FIREBASE_ENABLED=true
FIREBASE_PROJECT_ID=<your-project-id>
FIREBASE_DATABASE_URL=<database URL from step 2>
FIREBASE_CREDENTIALS_FILE=C:/secrets/ehm-firebase-admin.json
FIREBASE_WEB_API_KEY=<web API key from step 4>
FIREBASE_SYNC_INTERVAL_SECONDS=5
```
Restart the backend. The log shows `Firebase Realtime Database enabled (project=...)`.

Values you must supply (none are in the repository): **project ID, database URL, web API key,
service-account JSON file path**.

## 3. Data layout and rules

See `docs/HARDWARE_INTEGRATION_GUIDE.md` §5 for every path, who writes it and the rules.
Summary: `registry/{device_id}` (backend only) switches a device's access on/off;
`devices/{device_id}/{config,doses,commands,event_acks}` are written by the backend;
`devices/{device_id}/{status,events,command_acks}` by the device, which can only touch its own
subtree while its registry entry is active.

## 4. Local testing with the Firebase Emulator Suite (no real project needed)

Needs Java (installed) and Node.js. From `D:\ElderHealthMemory\firebase`:
```
npx --yes firebase-tools@14 emulators:start --only database,auth --project demo-ehm
```
(`demo-ehm` is a "demo" project ID: the emulators never contact Google.)
In a second terminal, from `D:\ElderHealthMemory`:
```
backend\.venv\Scripts\python -m pytest backend\tests\test_firebase_emulator.py -v
backend\.venv\Scripts\python -m pytest -c simulator\pytest.ini simulator\tests -v -k emulator
```
These tests skip themselves when the emulators are not running.

Manual run against the emulators:
```
# backend (PowerShell, from backend\)
$env:FIREBASE_ENABLED="true"; $env:FIREBASE_PROJECT_ID="demo-ehm"
$env:FIREBASE_DATABASE_URL="https://demo-ehm-default-rtdb.firebaseio.com"
$env:FIREBASE_WEB_API_KEY="fake-api-key"
$env:FIREBASE_DATABASE_EMULATOR_HOST="127.0.0.1:9000"; $env:FIREBASE_AUTH_EMULATOR_HOST="127.0.0.1:9099"
.venv\Scripts\python -m uvicorn app.main:app --port 8000
# simulator (from the project root)
backend\.venv\Scripts\python simulator\ehm_device_sim.py --transport firebase --auth-emulator 127.0.0.1:9099 --database-url "http://127.0.0.1:9000?ns=demo-ehm-default-rtdb"
```

## 5. Checks against the real project (after §1–2)

1. Pair the simulator: `backend\.venv\Scripts\python simulator\ehm_device_sim.py --transport firebase`.
2. In the Console *Data* tab you should see `registry/<id>` with `active: true` and
   `devices/<id>/config`.
3. In the simulator press `r` (ring) then `1` (OK); within a few seconds the dose shows
   "Reminder seen" in the web app, and `devices/<id>/events` is empty again.
4. Web app → Devices → *Identify*: the simulator prints IDENTIFY.
5. Console *Rules Playground*: simulate a read of `devices/<id>/config` as an authenticated user
   with uid `device_<other id>` → **denied**.
6. Revoke the device in the app: `registry/<id>/active` becomes `false`, `devices/<id>` disappears,
   the simulator returns to pairing.

Only after these checks pass can the live Firebase integration be considered working.
