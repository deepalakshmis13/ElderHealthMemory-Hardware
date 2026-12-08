# Phase 7: Prescription OCR (CRNN medicine-name suggestions)

MVP scope: a caretaker uploads a prescription image, selects one handwritten medicine name at a
time, gets the CRNN's **suggestion** for the name, then types and confirms every medication
detail. A medication is created only after explicit confirmation, through the existing
medication service.

Model details, accuracy and limits: [`ml/MODEL_REPORT.md`](../ml/MODEL_REPORT.md).

## Safety rules (enforced on the server)

| Rule | How |
|---|---|
| OCR output is a suggestion only | `POST …/extractions` stores a *draft* (`prescription_extractions`, status `pending`). It never creates a medication. |
| Nothing is invented | The model only reads a name. Strength, form, route, amount, unit, times, days, dates, instructions and number of doses come only from the caretaker. Required medication fields have no defaults (422 if missing). |
| Explicit confirmation | `POST …/confirm` requires all 8 confirmation flags = `true` (name, strength, form, dose, frequency, instructions, dates, total_doses). Any missing or `false` → 422, nothing written. |
| Uncertainty is visible | Every suggestion is labelled "Unverified suggestion" or "Low confidence". Low-confidence names (lowest character confidence < 0.8) are **not pre-filled**. |
| No double saving | The draft is locked (`pending` → `confirming`) atomically; a second confirm → 409. If schedule creation fails, the just-created medication is rolled back and the draft returns to `pending`. |
| Who | Only the managing caretaker (`manage`). Guardians and the patient account get 403 on every endpoint, including the image. |
| Private images | Stored under `backend/storage/` (git-ignored, never served statically). Returned only by the authenticated image endpoint, with `Cache-Control: no-store`. File type is detected from content (JPEG/PNG/WebP only), max 8 MB, max 40 MP, corrupt files rejected. |
| Audit | `prescription.uploaded`, `prescription.ocr_suggested`, `prescription.suggestion_discarded`, `prescription.medication_confirmed` (suggested vs confirmed name, all confirmations), `prescription.updated`, plus the normal `medication.created` (with `source: prescription`) and `schedule.created`. |

## API (all under `/api/patients/{patient_id}/prescriptions`, caretaker `manage` only)

| Method | Path | Purpose |
|---|---|---|
| POST | `` (multipart `file`) | Upload image → 201 prescription |
| GET | `` | List prescriptions with their suggestions |
| GET | `/{rid}` | One prescription |
| PATCH | `/{rid}` | `expected_medicine_count` (1–30) and/or `status` (`active` / `archived`) |
| GET | `/{rid}/image` | The private image bytes |
| POST | `/{rid}/extractions` | Body `{x, y, width, height}` (pixels of the displayed image) → CRNN suggestion |
| POST | `/{rid}/extractions/{eid}/discard` | Discard a pending suggestion |
| POST | `/{rid}/extractions/{eid}/confirm` | Body `{medication, schedule, total_doses, confirmations}` → creates medication (`source=prescription`) + schedule |

Changed: `medication_service.create_medication(..., source=MedicationSource.MANUAL)` gained an
optional `source` argument (default unchanged).

## Database

* `prescriptions`: patient, uploader, sanitised filename, detected content type, size, SHA-256, width/height (after EXIF orientation), storage key, `expected_medicine_count`, status. Index: (patient_id, created_at).
* `prescription_extractions`: crop box, suggested text, confidences, low-confidence flag, model file + hash, status, and on confirmation: confirmed name, `name_corrected`, `total_doses`, medication/schedule ids, who/when. Indexes: (prescription_id, created_at), (patient_id, status).

Indexes are created by Beanie at startup (no migration script needed).

## Frontend

* New page **Medicines → "Add from prescription photo"** (`/caretaker/patients/:id/prescriptions`).
* Upload → open → drag a box around one name (or "read whole image" for a photo of a single name) → **Read selected name**.
* Each suggestion shows a preview of the selected area, the suggested name and an uncertainty label.
* **Review and add medicine** runs three steps: the existing `MedicationForm` (name pre-filled only when not low-confidence) → the existing `ScheduleForm` → a summary with 8 checkboxes and an optional "number of doses". **Confirm and save medicine** stays disabled until every box is ticked.
* "How many medicines are on this prescription?" (caretaker-entered) with "N of M added" progress.

## Files

Created:
`ml/export_crnn_weights.py`, `ml/verify_numpy_parity.py`, `ml/MODEL_REPORT.md`,
`backend/app/ocr/__init__.py`, `backend/app/ocr/crnn.py`, `backend/app/ocr/assets/crnn_v2.npz`, `backend/app/ocr/assets/crnn_v2.json`,
`backend/app/models/prescription.py`, `backend/app/schemas/prescriptions.py`, `backend/app/services/prescription_service.py`,
`backend/app/services/storage.py`, `backend/app/routers/prescriptions.py`,
`backend/tests/test_prescriptions.py`, `backend/tests/fixtures/ocr/` (2 RxHandBD crops + a synthetic demo page),
`frontend/src/api/prescriptions.js`, `frontend/src/pages/caretaker/Prescriptions.jsx`,
`frontend/src/components/prescriptions/CropSelector.jsx`, `frontend/src/components/prescriptions/ConfirmMedicine.jsx`,
`frontend/src/pages/prescriptions.test.jsx`, `scripts/e2e_phase7.py`, `docs/PHASE7.md`.

Modified:
`backend/app/config.py` (`private_storage_dir`, `prescription_max_mb`), `backend/.env.example`,
`backend/requirements.txt` (python-multipart, numpy, pillow), `backend/app/main.py`, `backend/app/models/__init__.py`,
`backend/app/services/medication_service.py` (optional `source`), `frontend/src/api/client.js` (FormData bodies, blob responses),
`frontend/src/routes.jsx`, `frontend/src/pages/caretaker/Medications.jsx` (link), `frontend/src/test/utils.jsx` (`blob()` in fetch mock), `.gitignore` (`backend/storage/`).

`D:\HealthMemory_ML` was only read (no file there has a modification time from today).

## Setup

```powershell
cd backend
.\.venv\Scripts\python -m pip install -r requirements.txt   # adds python-multipart, numpy, pillow
```

No PyTorch is needed to run the app. PyTorch (here: the global Python 3.13) is needed only to re-run
`ml/export_crnn_weights.py` or `ml/verify_numpy_parity.py`.

## Manual test

1. Start MongoDB, the backend and the frontend as usual. Log in as your caretaker.
2. Open a patient → **Open medicines** → **Add from prescription photo**.
3. Upload `backend/tests/fixtures/ocr/demo_prescription.jpg` (a synthetic page with two real RxHandBD handwriting crops) or your own photo.
4. Press **Open**, drag a box around "Neurolin", press **Read selected name**. Expect the suggestion "Neurolin" labelled *Unverified suggestion*.
5. **Review and add medicine**: the name is filled in, everything else is empty. Fill the form → **Next: dose times** → set times → **Next: check and confirm**. The save button stays disabled until all 8 boxes are ticked. Save.
6. Back on **Medicines**, the medicine appears with its times, and today's doses appear.
7. Select a blank area and read it: expect *Low confidence*, and the name field is left empty.
8. Log in as a guardian: the prescriptions page shows "You don’t have access to this page".

## Deferred / limitations

* No automatic text detection: the caretaker selects each name by hand (the model cannot read pages).
* Real-world accuracy on phone photos is unknown. Validation exact-match is 29 % with the inference method (see the model report).
* The image cannot be rotated in the app. Photos are shown and cropped in their EXIF orientation.
* Prescriptions cannot be deleted (archive only). There is no retention policy yet.
* Storage is a local folder. A cloud bucket (S3/R2) adapter is needed at deployment.
