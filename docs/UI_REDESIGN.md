# UI / UX redesign (navigation and visual refresh)

Frontend only. No backend API, model or permission changes. Every Phase 1–8 feature keeps its
component and API calls; this change reorganises navigation and restyles the app.

## Theme

Tokens live in `frontend/tailwind.config.js`:

- `brand` is the sage / dark-teal scale (600 = #477D6C primary, 700 = #245B4B, 50 = #EAF2ED).
- `slate` is re-tinted to green neutrals (900 = #263B34 text, 50 = #F6F8F5 background), so
  existing pages use the new theme without renaming classes.
- `accent` is the lavender (#A9A0D5).

Icons come from `lucide-react`. Shared pieces are in `src/components/ui.jsx` (PageHeader,
Breadcrumbs, StatTile, EmptyState, TileLink) and `LinkButton` in `Button.jsx`.

## Shell (`src/layouts/AppLayout.jsx`, `src/navigation/nav.js`)

- **Header:** branding, an alerts bell with the unread count (caretaker and guardian; red when
  something urgent is open) and an account menu.
- **Sidebar:** grouped per role. The desktop sidebar collapses to icons and the choice is kept
  in localStorage (`ehm.sidebar.collapsed`). On mobile and tablet the sidebar is a slide-out
  drawer that closes on Escape or when you navigate.
- Every role gets Sign out under ACCOUNT.
- Patient pages use larger type (`.senior`) and taller navigation targets.

## Route map

| Navigation item | Route | Page |
|---|---|---|
| **Caretaker** | | |
| Overview | `/caretaker` | dashboard: patients, today's doses, unread alerts, devices online, today's activity |
| Patients | `/caretaker/patients` | new list page |
| Medicines & Schedules | `/caretaker/medicines` | patient picker → `/caretaker/patients/:id/medications` |
| Prescription Scanner | `/caretaker/prescriptions` | picker → `…/:id/prescriptions` |
| Wellbeing | `/caretaker/wellbeing` | picker → `…/:id/wellbeing` |
| Alerts & Notifications | `/caretaker/alerts` | unchanged alert centre |
| Family Voice Reminders | `/caretaker/voice` | picker → `…/:id/voice` |
| Devices | `/caretaker/devices` | unchanged |
| Care Team | `/caretaker/care-team` | picker → `…/:id/care-team` |
| Settings | `/caretaker/settings` | account details (read-only) |
| Patient workspace tabs | `/caretaker/patients/:id` + `''`, `medications`, `prescriptions`, `doses`, `wellbeing`, `voice`, `devices`, `care-team` | tabs: Overview, Medicines, Prescriptions, Dose History, Wellbeing, Voice Reminders, Devices, Care Team |
| **Guardian** | | |
| Home | `/guardian` | invitations, alerts, linked patients with dose and mood updates (only when permitted) |
| Linked Patients | `/guardian/patients` | list |
| Medicines & Adherence | `/guardian/medicines` | picker → `/guardian/patients/:id/medicines` |
| Wellbeing Updates | `/guardian/wellbeing` | shown only if some patient grants `view_mood` / `view_journal` |
| Record Voice Messages | `/guardian/voice` | picker → `…/:id/voice` (`record_voice`) |
| Notifications | `/guardian/alerts` | alert centre |
| My Profile | `/guardian/profile` | account |
| Patient workspace tabs | `/guardian/patients/:id` + `''`, `medicines`, `wellbeing`, `voice` | tabs are filtered by permission |
| **Patient** | | |
| Home | `/patient` | greeting, next reminder, today's medicines, mood prompt, family messages, journal and breathing links, coming up next |
| My Medicines / Today's Schedule / Dose History | `/patient/medicines`, `/schedule`, `/history` | |
| Mood Check-in / Journal & Voice Notes / Breathing / Daily Positive Message | `/patient/mood`, `/journal`, `/breathing`, `/message` | split out of the wellbeing page |
| Family Voice Messages / My Care Team | `/patient/voice-messages`, `/care-team` | see limitations |
| My Profile | `/patient/profile` | account plus "My details" |
| *(kept)* | `/patient/wellbeing` | the original all-in-one wellbeing page, for existing links |

All earlier URLs still work, including the links the backend puts on alerts (`/caretaker/devices`,
`/caretaker/patients/:id/medications`, `…/wellbeing`, `/guardian/patients/:id`).

## Moved content

- The caretaker patient page's care team section moved to the patient's **Care Team** tab.
- The guardian's medicine list and dose history moved to the patient's **Medicines** tab;
  today's doses stay on the guardian Overview tab.

## Known limitations

- **Patient › Family Voice Messages:** the API lets only caretakers and permitted guardians
  list recordings (`RECORD_VOICE`), so the page explains how messages reach the device. It
  doesn't list them.
- **Patient › My Care Team:** listing members requires `MANAGE`, so the page shows the emergency
  contact from the profile and "Talk to someone". It doesn't show a member list.
- **Unlinked patient account:** every feature needs the linked profile (the server returns no data
  otherwise). All pages stay reachable and show a "not connected yet" message plus any waiting
  invitation.
- **Settings / My Profile:** read-only. There is no API for changing account details.
- **Dashboard figures:** come only from the existing endpoints. "Devices online" is the server's
  `connection` field, worked out from the device's last report.
