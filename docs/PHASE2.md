# Phase 2: Patients and care team

Spec (Architecture & Design Spec v0.1): *"Caretaker onboarding, patient create/edit,
multi-patient dashboard, guardian invitations with permissions, patient login."*
Done when: *"One caretaker manages 2 patients; a guardian invited to one cannot see the other."*
Verified both in automated tests and in a live run (see below).

## Decisions

| Topic | Decision |
|---|---|
| Patient-account linking | **Self-invitation** (approved by the project owner on 6 Dec 2026). The caretaker invites the patient's registered *Patient* account with role `self`. On acceptance `patients.user_id` is set and a `self` membership is created. One account ↔ one profile, enforced by a unique index. The caretaker never knows the patient's password |
| Invitation binding | An invitation is bound to an **existing** account (`invitee_user_id`) when created, and the account type must match (guardian → Guardian, self → Patient). Only that account can accept, via the link or from its dashboard |
| Token placement | The spec lists `POST /invitations/{token}/accept`, but request logs record URL paths. So the token goes in the **request body** (`POST /api/invitations/accept`), and the shareable link carries it after `#`, which browsers never send to servers. The accept page then removes it from the address bar |
| Email | No email provider is configured. The API returns the token once, with `delivery: "manual_link"`, and the UI says plainly that no email was sent and shows a copyable link |
| Guardian permissions | The caretaker chooses them per invitation. Defaults: medicines, adherence, voice recording and alerts on; mood and journal off. **`manage` can never be granted to a guardian**: the field doesn't exist in the guardian-permissions schema (extra fields are rejected), and the permission check ignores `manage` on non-caretaker memberships |
| Duplicate patients | A caretaker can't create two patients with the same name (case-insensitive) and date of birth. Different caretakers can |
| Profile visibility | Any **active** member (caretaker, guardian, self) may view the basic profile. Only a managing caretaker may edit it or see or change the care team |

## Database (MongoDB)

New collections (indexes are created automatically at startup by Beanie):

| Collection | Fields | Indexes |
|---|---|---|
| `patients` | full_name, preferred_name, date_of_birth, phone, address, timezone (IANA, default Asia/Kolkata), language, emergency_contact {name, relationship, phone}, user_id (linked patient account), config_version, created_by, created_at, updated_at | created_by; **unique user_id when set** |
| `invitations` | patient_id, email, invitee_user_id, role (guardian / self), relationship, permissions, **token_hash** (SHA-256), status (pending / accepted / declined / revoked / expired), expires_at, accepted_at, responded_at, created_by, created_at | unique token_hash; (patient_id, created_at); (invitee_user_id, status); **unique (patient_id, invitee_user_id) while pending** |
| `audit_logs` | actor_id, action, target_type, target_id, patient_id, before, after, at | target_id; (patient_id, at) |

Changed: `patient_memberships` gained `invitation_id`. No migration is needed (the field is optional).

Audit actions: `patient.created`, `patient.updated` (changed fields only, before and after),
`invitation.created`, `invitation.revoked`, `invitation.accepted`, `invitation.declined`,
`membership.created`, `membership.reactivated`, `membership.updated`, `membership.revoked`,
`patient.account_linked`. Tokens, token hashes and passwords are never written to audit logs
(the audit service also strips those keys defensively).

`config_version` goes up when device-relevant fields change (name, preferred name, time zone,
language), ready for the device sync in Phase 4.

## API

All routes need `Authorization: Bearer <access token>`. "Manager" means a caretaker
account with an active caretaker membership that has `manage`.

| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/api/patients` | any role | Patients with an **active** membership for the caller. Managers also get `care_team` counts |
| POST | `/api/patients` | caretaker | Creates the patient and the creator's managing membership. 409 `duplicate_patient` |
| GET | `/api/patients/{pid}` | active member | Includes `my_access` (role, relationship, permissions, can_manage) |
| PATCH | `/api/patients/{pid}` | manager | Partial update. `null` clears optional fields; name, DOB, time zone and language can't be cleared |
| GET | `/api/patients/{pid}/members` | manager | Active members with names and emails |
| PATCH | `/api/patients/{pid}/members/{uid}` | manager | Guardians only: permissions (no `manage`) and relationship |
| DELETE | `/api/patients/{pid}/members/{uid}` | manager | Removes a guardian or unlinks the patient account. Caretaker memberships can't be removed here |
| POST | `/api/patients/{pid}/invitations` | manager | `{email, role: guardian\|self, relationship?, permissions?}`. Returns `invite_token` **once** |
| GET | `/api/patients/{pid}/invitations` | manager | All invitations with their current status (expired ones are shown as `expired`) |
| POST | `/api/patients/{pid}/invitations/{iid}/revoke` | manager | Pending only |
| GET | `/api/invitations/mine` | any role | Pending, unexpired invitations addressed to the caller |
| POST | `/api/invitations/accept` | invited account | Body `{token}` |
| POST | `/api/invitations/{iid}/accept` | invited account | From the dashboard |
| POST | `/api/invitations/{iid}/decline` | invited account | |

The Phase 1 `/api/{role}/home` endpoints still exist; the frontend now uses `/api/patients` instead.

Error codes: `forbidden` (403, also returned for patients that don't exist, so IDs can't be
probed), `invitee_not_found` (404), `wrong_account_type` (422 on invite, 403 on accept),
`already_member`, `invitation_pending`, `patient_already_linked`, `account_already_linked`,
`invitation_not_pending` (409), `invitation_expired` (410), `invalid_invitation` (404),
`invitation_not_yours` (403). A malformed ID returns 422.

## Security summary

- **All checks are on the backend.** Every patient route loads the caller's membership in
  `app/core/permissions.py`. Frontend route guards only exist for usability.
- **IDOR:** IDs are validated as ObjectIds (422 if malformed). "Not found" and "not allowed" give
  the same 403. Revoking an invitation checks that it belongs to the patient in the URL. Someone
  else's invitation ID returns 404.
- **Privilege escalation:** `manage` is honoured only on caretaker memberships held by caretaker
  accounts. Guardians can't be given `manage`. Protected fields (`user_id`, `created_by`,
  `config_version`) are rejected in request bodies.
- **Invitations:** 256-bit random tokens; only the SHA-256 hash is stored. They expire after 7 days,
  work only for the invited account, and are single-use. Acceptance is an atomic conditional
  update (`pending` and not expired → `accepted`), so parallel or stale requests can't both
  succeed. Duplicate pending invitations are blocked by a partial unique index. Duplicate
  memberships are blocked by the unique (patient_id, user_id) index. A revoked member is
  reactivated rather than duplicated.
- **Logs:** tokens never appear in URLs, request logs, application logs or audit logs.
  Automated tests and the live run both confirmed this.

## Frontend

| Route | Who | Page |
|---|---|---|
| `/caretaker` | caretaker | Patient list with care-team status, **+ Add patient** |
| `/caretaker/patients/new` | caretaker | Patient form (validation mirrors the backend) |
| `/caretaker/patients/:id` | caretaker | Profile with edit, care team (edit access, remove), invitations (status, revoke), invite form with one-time copyable link |
| `/guardian` | guardian | Pending invitations (accept / decline) and linked patients |
| `/guardian/patients/:id` | guardian | Read-only profile and "Your access" |
| `/patient` | patient | Pending self-link invitation, or own details (read-only, large text) |
| `/invite#token=…` | any signed-in role | Accept via link. The token survives the sign-in redirect and is then removed from the URL |

## Verification (6 Dec 2026)

- **Backend:** `pytest`, 94 passed: auth, roles, security and permissions 45 (2 of them new in Phase 2, for the tightened `manage` rule); patients 23; invitations and care team 26.
  Two security protections were deliberately broken and the tests were confirmed to fail. This
  showed a gap: the concurrency test didn't exercise the atomic claim, so a dedicated
  stale-invitation race test was added.
- **Frontend:** `vitest`, 54 passed (API client, auth, protected routes, patient form, caretaker
  dashboard / create / edit / invite / revoke / remove, guardian accept / decline / view, patient
  home, invite link including through sign-in). `vite build` is clean; `npm audit` reports 0 vulnerabilities.
- **Live run** through the frontend dev-server proxy: 41 of 41 checks passed. Covered: two caretakers and
  three patients, a duplicate rejected, edits, cross-caretaker 403s, invitations (manual link,
  duplicate, unregistered, wrong type, non-manager, manage-escalation), wrong-account / invalid /
  reused / expired links, dashboard accept, patient self-link, guardians with two patients, two
  guardians on one patient, guardian and patient denials, removal (access lost immediately), audit
  actions, no tokens in the DB / audit / logs. All test data was removed afterwards.
- **Not verified:** clicking through the UI in a real browser. Use the manual checklist in the README.

## Not in Phase 2 (by design)

Medications, schedules, adherence, alerts and notifications, voice, OCR, wellbeing, devices,
email delivery, inviting additional caretakers, and deleting or archiving patients.
