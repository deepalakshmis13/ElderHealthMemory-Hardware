# Phase 1: Foundations and auth

Source of truth: *Elder Health Memory — Architecture & Design Spec (v0.1)*, 6 Dec 2026
(the approved spec PDF). Phase 1 per the spec: *"Repo, Atlas cluster, FastAPI skeleton,
users, JWT login/refresh, roles, memberships and permission checks; React shell with
Login/Register."*
Done when: *"pytest: each role can only reach its allowed endpoints; login works in the browser."*

## What was built

### Backend (`backend/app`)

| Module | Purpose |
|---|---|
| `config.py` | Settings from `.env` (pydantic-settings). Rejects a missing, short or placeholder `JWT_SECRET`; production requires secure cookies |
| `db.py` | MongoDB connection (ping on startup) and Beanie initialisation |
| `models/user.py` | `users`: name, email (unique, lower-cased), phone, `password_hash` (Argon2id), `account_type` (caretaker / guardian / patient), `is_active`, timestamps |
| `models/patient_membership.py` | `patient_memberships` exactly as in the spec: patient_id, user_id, role (caretaker / guardian / self), relationship, permissions {view_medications, view_adherence, view_mood, view_journal, record_voice, receive_alerts, manage}, status (invited / active / revoked); unique (patient_id, user_id) |
| `models/auth_session.py` | `auth_sessions`: one row per refresh token (SHA-256 hash only), with a TTL index for expiry |
| `core/security.py` | Argon2id hashing, JWT access tokens, refresh-token generation and hashing |
| `core/deps.py` | `get_current_user` (Bearer JWT) and `require_roles(...)` |
| `core/permissions.py` | `require_patient_permission(user, patient_id, permission)`, the spec's per-patient rule |
| `core/errors.py` | One JSON error format; validation errors never echo submitted values |
| `core/logging.py` | Log setup and request logging (method, path, status, duration, request id). No bodies, tokens or cookies are logged; emails are masked |
| `services/auth_service.py` | Register, authenticate, create / rotate / revoke sessions |
| `services/login_throttle.py` | After 5 failed logins per email + IP within 15 minutes, further attempts get 429 |
| `routers/auth.py`, `health.py`, `home.py` | API below |

### API

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/api/health` | — | DB reachability |
| POST | `/api/auth/register` | — | Creates the account and signs the user in (201). 409 if the email is taken |
| POST | `/api/auth/login` | — | Returns an access token and sets the refresh cookie. The same 401 is returned for a wrong password and an unknown email |
| POST | `/api/auth/refresh` | refresh cookie | Rotates the refresh token and returns a new access token |
| POST | `/api/auth/logout` | refresh cookie | Revokes the session and clears the cookie |
| GET | `/api/auth/me` | Bearer | Current user |
| GET | `/api/caretaker/home` | Bearer, caretaker | The user's real profile and patient memberships |
| GET | `/api/guardian/home` | Bearer, guardian | as above |
| GET | `/api/patient/home` | Bearer, patient | as above |

Error shape: `{"error": {"code": "...", "message": "...", "details": [{"field", "message"}] | null}}`.

### Frontend (`frontend/src`)

- `api/client.js`: fetch wrapper. Keeps the access token **in memory only**. On a 401 it
  refreshes once and retries. Concurrent refreshes share one request, so React StrictMode
  double-mounts can't trigger the server's token-reuse protection.
- `auth/AuthContext.jsx`: restores the session from the cookie on load; login, register, logout.
- `auth/ProtectedRoute.jsx`: sends anonymous users to `/login` and wrong roles to `/forbidden`.
  This is for usability only; the backend enforces access on every request.
- `pages/auth/Login.jsx`, `Register.jsx`: responsive (brand panel on desktop, single column on
  phones), large touch targets, labelled inputs with accessible error messages, show/hide
  password, and client-side validation that mirrors the backend rules.
- `pages/{caretaker,guardian,patient}`: role homes loading `/api/{role}/home` through TanStack
  Query. They have loading, error-with-retry and empty states, and show no hard-coded data.

## Security decisions

- **Passwords**: Argon2id (argon2-cffi defaults: m=64 MiB, t=3, p=4). Hashes are upgraded
  automatically on login if parameters change. A plain password is never stored, logged or returned.
- **Timing**: login with an unknown email still runs one Argon2 verification, so response
  time doesn't reveal which emails exist.
- **Access token**: HS256 JWT, 15 minutes, claims `sub`, `role`, `type=access`, `iat`, `nbf`,
  `exp`, `jti`. The role is **re-read from the database on every request**, so a role change
  or account disable takes effect immediately.
- **Refresh token**: 64-char random opaque string in an `HttpOnly` cookie scoped to
  `Path=/api/auth`, `SameSite=Lax` (configurable), `Secure` in production. Only its SHA-256
  hash is stored. It rotates on every refresh. **Re-use of a rotated token revokes every
  session of that user** (theft detection).
- **Self-registration with a role** is safe because a role grants no access to any patient
  by itself: all patient data is gated by `patient_memberships`, which only caretakers can
  create (Phase 2).
- **Secrets**: only in `backend/.env` (git-ignored). Verified that the production frontend
  bundle contains neither the JWT secret nor any MongoDB URI.
- **CORS**: explicit origin allow-list with credentials. `*` is refused in production.
  `/docs` and `/openapi.json` are disabled in production.

## Verification performed (6 Dec 2026)

- `pytest`: **43 passed** (security, auth, roles, permissions) against real MongoDB 8.3.
- `vitest`: **22 passed** (API client, login, register, protected routes).
- `vite build`: success. `npm audit`: 0 vulnerabilities.
- Live run (uvicorn + vite dev server, requests through the Vite proxy): health 200;
  register caretaker / guardian / patient 201; login (case-insensitive email) 200 with
  `HttpOnly; Path=/api/auth; SameSite=lax` cookie; wrong password 401; `/me` 401 without
  token and 200 with it; caretaker token → `/caretaker/home` 200, `/guardian/home` 403,
  `/patient/home` 403; refresh 200; logout 200; refresh after logout 401. MongoDB documents
  contain only `$argon2id$` hashes and no plaintext. Logs contain no passwords, tokens or full
  emails. Test accounts were removed afterwards.
- **Not verified**: clicking through the UI in a real desktop or phone browser. That
  flow is covered by jsdom component tests and the live API run above, but a manual check
  in Chrome is still the spec's "login works in the browser" step.

## Deviations and notes

| Item | Decision |
|---|---|
| ODM driver | Spec says "Beanie ODM (on Motor)". Beanie 2.x has replaced Motor (deprecated by MongoDB) with PyMongo's native async client. Same ODM, current driver |
| React Router | v7.18 (React 18 compatible). 6.x has open high-severity advisories |
| Tailwind | v3.4, matching the spec's `tailwind.config.js` |
| `auth_sessions` collection | Not in the spec's collection list. Added so logout and refresh-token revocation actually work server-side |
| Layouts | One shared `AppLayout` for now. The spec's separate Caretaker / Guardian / Patient layouts will be split when role-specific navigation exists (Phase 2+) |
| Database during development | No Atlas URI was available, so development and tests used local MongoDB 8.3. The Windows MongoDB service on this machine crashes in its diagnostics (FTDC) collector, so `scripts/start-mongodb-local.ps1` runs `mongod` with that collector disabled. Switching to Atlas only means changing `MONGODB_URI` |
| `PROJECT_REQUIREMENTS.md` | Not present in the workspace. The approved spec PDF was used as the requirements source |
| PWA manifest / service worker | Deferred to the phase that needs them (push alerts, Phase 6) |

## Not in Phase 1 (by design)

Patient records, invitations, medications, schedules, adherence, voice, device API, alerts,
OCR, wellbeing, Docker / deployment. `D:\HealthMemory_ML` was read only to list its contents
and was not modified.
