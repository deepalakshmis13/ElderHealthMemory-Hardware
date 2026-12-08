# Phase 8: Mental wellbeing and voice journalling

The patient's own account gets a calm **My wellbeing** page. It has:
* a daily kind message (can be read aloud)
* a mood check-in with five large faces
* a journal you can type or speak into (optional speech-to-text, optional saved voice)
* past entries
* guided breathing
* an "I need to talk to someone" button with help numbers

The caretaker gets a **Wellbeing** page with:
* a 14-day mood trend and weekly counts
* check-in notes
* journal entries the patient chose to share
* plain-language **prompts for attention**, each with "Why am I seeing this?", which the caretaker marks as reviewed

Guardians see what their permissions allow.

**Nothing here is a diagnosis.** No clinical terms are used. The prompts are simple, visible rules
that ask a person to check in. The pages say so ("This is not a medical test and does not give a diagnosis").

## Who sees what (enforced on the server)

| | Patient (own account) | Managing caretaker | Guardian with `view_mood` | Guardian with `view_journal` | Others |
|---|---|---|---|---|---|
| Check in, write journal, breathing, ask for help | ✓ | 403 | 403 | 403 | 403 |
| Mood values / 14-day trend | ✓ | ✓ | ✓ | (only with `view_mood`) | 403 |
| Check-in notes | ✓ | ✓ | hidden | hidden | – |
| Journal: "Only me" | ✓ | never | never | never | – |
| Journal: "Me and my caretaker" | ✓ | ✓ | – | never | – |
| Journal: "My whole care team" | ✓ | ✓ | – | ✓ | – |
| Edit sharing / delete an entry | ✓ (own) | 403 | 403 | 403 | – |
| Prompts for attention, mark reviewed | – | ✓ | never | never | – |

* Hidden entries return **404**, not 403, so their existence is not revealed.
* `view_mood` and `view_journal` already existed (Phase 2). Both are **off** by default for guardians. The
  caretaker turns them on in the care-team settings.
* Deleting an entry removes its text and recording, not just hides them.
* The audit log records *that* an entry was created, changed or deleted, and its sharing level. It **never** stores the text.
* Guardians are not shown prompts on the wellbeing page. Since Phase 6, guardians with `receive_alerts` + `view_mood` get a short generic alert (no notes, no evidence).

## Speech-to-text: how it works and its limits
* It uses the **browser's own speech recognition** (Web Speech API). It is **off by default**. Before turning it on, the
  patient is told: *"Your browser sends the sound to its own online speech service (Google in Chrome, Microsoft in
  Edge)… Leave this off to keep your voice private; you can type instead."*
* Speech is recognised in the patient's language from their profile (English → `en-IN`, Tamil → `ta-IN`, Hindi → `hi-IN`, …).
* The words appear in the normal text box. The patient is asked to correct mistakes, and can edit everything before saving.
  The entry is labelled "Written from speech by the browser; may contain mistakes."
* It works in **Chrome, Edge and Safari** and needs internet. It does **not** work in Firefox. There, the page says so, and the
  voice can still be saved and the words typed.
* **No server-side speech-to-text** (Whisper etc.). It would need PyTorch or a large model download, which the "no heavy
  dependencies" rule excludes. It is listed under Deferred.
* The voice recording itself (optional, up to 2 minutes) is converted on our server to 16 kHz mono WAV and stored in
  private storage. It is never sent to a third party by us.

## Prompts for attention (not a diagnosis)

| Rule | When | Level |
|---|---|---|
| **W1** Several low moods | 3 or more "Low"/"Very low" check-ins in the last 5 | Worth a check-in |
| **W2** Quiet for a few days | No check-in, journal or activity for 3+ days, **after** a regular habit (5+ check-ins in the 2 weeks before) | Worth a check-in |
| **W3** Missed medicines | 2+ doses marked missed in the last 24 hours | Worth a check-in |
| **HELP** Asked to talk to someone | The patient pressed "I need to talk to someone" | Please contact soon |

* Each prompt lists its evidence (dates and values) and says which rule fired.
* While a prompt for a rule is open, no second one is raised for that rule. Every help request is its own prompt.
* Rules are checked after each check-in and whenever the caretaker opens the page. There is no background job.
* Journal text is **never** analysed. There is no keyword or sentiment scanning, which would be unreliable and intrusive.
* Help numbers shown (India):
  * 112 (emergency)
  * Tele-MANAS 14416 / 1-800-891-4416 (Government of India, free, 24 hours)
  * Elderline 14567 (senior citizens)
* **Update (Phase 6):** every prompt also becomes an in-app alert (help requests are urgent), shown in the header badge
  and alert centre, and resolving either one closes both. There is still no push, SMS or email, so the patient is told:
  "Your caretaker will see your request as an urgent alert in the app. If you need someone right now, call one of these numbers."
  See docs/PHASE6.md.

## API (`/api/patients/{pid}/wellbeing/…`, user JWT)

| Method | Path | Who |
|---|---|---|
| GET | `/today` | patient: message, today's mood, breathing exercises, help numbers, disclaimer |
| POST | `/moods` `{mood 1–5, note?}` | patient: one per local day (again = update) → reply + message |
| GET | `/moods?days=30` | patient, caretaker, guardian `view_mood` (no notes) |
| POST | `/journal` multipart `text`, `visibility`, `transcript_source`, `file?` | patient |
| GET | `/journal` | patient (all own), caretaker/guardian (what is shared with them) |
| GET | `/journal/{id}/audio` | same visibility rules; `Cache-Control: no-store` |
| PATCH / DELETE | `/journal/{id}` | patient, own entries |
| POST | `/activities` `{type: breathing\|message, duration_s}` | patient |
| POST | `/help` `{note?}` | patient → urgent prompt |
| GET | `/overview` | `view_mood`: 14 days, 7-day average/counts; prompts only for the caretaker |
| POST | `/flags/{id}/review` `{note?}` | caretaker |

## Database (new collections)
* `mood_checkins` (unique patient + local date)
* `journal_entries` (text, transcript source, visibility, optional audio key, soft-delete with content removed)
* `wellbeing_activities`
* `wellbeing_flags` (rule, severity, explanation, evidence, review; unique per rule and evidence)

Voice journal files are in `backend/storage/patients/<pid>/journal/<entry>.wav` (private, git-ignored).

## Files
Created:
* Backend: `backend/app/models/wellbeing.py`, `backend/app/schemas/wellbeing.py`,
  `backend/app/services/wellbeing_service.py`, `backend/app/services/wellbeing_content.py`,
  `backend/app/routers/wellbeing.py`, `backend/tests/test_wellbeing.py`
* Frontend:
  * `frontend/src/api/wellbeing.js`
  * `frontend/src/components/wellbeing/{JournalComposer,JournalList,BreathingExercise,MoodTrend}.jsx`
  * `frontend/src/pages/patient/Wellbeing.jsx`, `frontend/src/pages/shared/WellbeingOverview.jsx`
  * `frontend/src/pages/wellbeing.test.jsx`
* Scripts and docs: `scripts/e2e_phase8.py`, `docs/PHASE8.md`

Modified:
* `backend/app/main.py`, `backend/app/models/__init__.py`
* `backend/app/services/audio.py`: `to_device_clip(..., max_seconds=15)`. The length limit is now a parameter (journal: 120 s);
  reminder clips are unchanged.
* `frontend/src/routes.jsx`, `frontend/src/pages/patient/Home.jsx` (wellbeing card),
  `frontend/src/pages/caretaker/PatientDetail.jsx` (Wellbeing card), `frontend/src/pages/guardian/PatientView.jsx`
  (Wellbeing card when `view_mood` or `view_journal`)
* `README.md`

## Manual test
Use `http://localhost:5173` (microphone and speech recognition need localhost or HTTPS) and Chrome or Edge.

1. **Caretaker** → patient → Care team → **Edit access** on a guardian: tick "See mood check-ins". Leave "See shared journal entries" off for now.
2. **Patient account** → Home → **Open my wellbeing page**.
   * Tap **🔊 Read it to me** on the kind message.
   * Type a note and tap **Low**. A kind reply appears. Tap **Good**: the answer changes (one check-in per day).
   * Journal: type a sentence, choose **Me and my caretaker** → **Save my entry**.
   * Journal by voice: tick **Turn my spoken words into text** (read the notice) → **🎤 Start speaking** → speak →
     **Stop**. The words appear in the box: correct them, keep **Only me** → save. Listen to it under *My past entries*.
   * **Start breathing** → follow the circle to the end ("Well done").
   * **I need to talk to someone** → add a note → **Tell my caretaker**. Check that the phone numbers are tappable links.
3. **Caretaker** → patient → **Open wellbeing**:
   * "Asked to talk to someone" (Please contact soon), with "Why am I seeing this?" and the note.
   * The trend shows today's mood, and the check-in note is listed.
   * Only the "Me and my caretaker" entry is shown, not the private one.
   * Type what you did → **Mark as reviewed**.
4. **Guardian** → patient → **See wellbeing**: the trend is shown, with no prompts, no notes, and "You do not have permission to read
   shared journal entries." Turn on "See shared journal entries" as the caretaker. The guardian still sees nothing, until the patient
   changes an entry to **My whole care team**.
5. Patient: delete an entry. It disappears for the caretaker too.
6. (Optional) **Low moods prompt:** check in "Low"/"Very low" on 3 different days. The caretaker sees "Several low moods".

## Tested vs not tested

| | |
|---|---|
| Backend rules, permissions, visibility, notes hiding, voice entries, deletion, audit without text, all four prompt rules, review | 17 automated tests |
| Patient page, mood check-in, typed journal, speech-to-text flow (mocked browser speech + microphone), sharing change, delete, help, breathing timer, caretaker review, guardian limits | 10 frontend tests |
| Whole flow against the running dev server | `scripts/e2e_phase8.py` (all checks passed) |
| Real microphone, real browser speech recognition quality (accents, Tamil/Hindi), screen-reader pass | **Not tested by me**; please check manually |

## Deferred
* Server-side / offline speech-to-text (would need a large model).
* Push/SMS/email delivery of prompts (in-app alerts were added in Phase 6).
* Caretaker-configurable rule thresholds; multilingual kind messages (English only now).
* Retention policy for journal recordings.
