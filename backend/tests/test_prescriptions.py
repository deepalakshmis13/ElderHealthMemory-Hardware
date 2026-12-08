"""Phase 7: prescription upload, CRNN suggestions and caretaker confirmation.

Uses real crops from the RxHandBD validation split (copied into tests/fixtures/ocr; the
ML project itself is never touched) and a synthetic demo page built from them.
"""

import io
from pathlib import Path

import pytest
from PIL import Image

from app.models.audit_log import AuditLog
from app.models.medication import Medication
from app.models.prescription import PrescriptionExtraction
from app.models.schedule import Schedule
from tests.phase3_helpers import add_med, care, med_payload  # noqa: F401

FIX = Path(__file__).parent / "fixtures" / "ocr"
PAGE = (FIX / "demo_prescription.jpg").read_bytes()
NEUROLIN_BOX = {"x": 40, "y": 150, "width": 380, "height": 380}  # where the demo page holds each crop
DEXTER_BOX = {"x": 470, "y": 150, "width": 380, "height": 380}
ALL_CONFIRMED = {k: True for k in ("name", "strength", "form", "dose", "frequency", "instructions", "dates", "total_doses")}


@pytest.fixture(autouse=True)
def private_storage(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "private_storage_dir", str(tmp_path / "storage"))
    return tmp_path / "storage"


def rx_url(pid: str) -> str:
    return f"/api/patients/{pid}/prescriptions"


@pytest.fixture
def upload(client):
    async def _upload(who, pid, data: bytes = PAGE, name: str = "rx.jpg", ctype: str = "image/jpeg", expect=201):
        r = await client.post(rx_url(pid), files={"file": (name, data, ctype)}, headers=who.headers)
        assert r.status_code == expect, r.text
        return r.json()

    return _upload


@pytest.fixture
def suggest(client):
    async def _suggest(who, pid, rid, box=NEUROLIN_BOX, expect=201):
        r = await client.post(f"{rx_url(pid)}/{rid}/extractions", json=box, headers=who.headers)
        assert r.status_code == expect, r.text
        return r.json()

    return _suggest


def confirm_body(**overrides):
    body = {
        "medication": med_payload(name="Neurolin", strength="10 mg", start_date="2026-12-01"),
        "schedule": {"times": ["08:00", "20:00"], "days_of_week": [0, 1, 2, 3, 4, 5, 6]},
        "total_doses": 20,
        "confirmations": dict(ALL_CONFIRMED),
    }
    body.update(overrides)
    return body


async def med_count(pid: str) -> int:
    from beanie import PydanticObjectId

    return await Medication.find(Medication.patient_id == PydanticObjectId(pid)).count()


# ---------------------------------------------------------------- upload + storage


async def test_upload_stores_image_privately(client, care, upload, private_storage):
    rx = await upload(care.ct, care.pid, name="..\\..\\evil<name>.jpg")
    assert rx["content_type"] == "image/jpeg" and rx["width"] == 900 and rx["height"] == 700
    assert rx["original_filename"] == "evil<name>.jpg"  # path parts stripped
    files = list(private_storage.rglob("original.jpg"))
    assert len(files) == 1 and files[0].read_bytes() == PAGE
    assert care.pid in str(files[0]) and rx["id"] in str(files[0])

    r = await client.get(f"{rx_url(care.pid)}/{rx['id']}/image", headers=care.ct.headers)
    assert r.status_code == 200 and r.content == PAGE
    assert r.headers["cache-control"] == "no-store" and r.headers["content-type"] == "image/jpeg"
    assert await AuditLog.find_one(AuditLog.action == "prescription.uploaded") is not None


async def test_upload_rejects_non_images_and_large_files(client, care, upload, settings, monkeypatch):
    await upload(care.ct, care.pid, data=b"not an image at all", name="x.jpg", expect=422)
    await upload(care.ct, care.pid, data=b"", expect=422)
    gif = io.BytesIO()
    Image.new("RGB", (100, 100)).save(gif, "GIF")
    await upload(care.ct, care.pid, data=gif.getvalue(), name="x.gif", ctype="image/gif", expect=422)
    truncated = PAGE[: len(PAGE) // 2]
    await upload(care.ct, care.pid, data=truncated, expect=422)
    monkeypatch.setattr(settings, "prescription_max_mb", 1)
    await upload(care.ct, care.pid, data=b"\xff" * (1024 * 1024 + 10), expect=413)
    r = await client.get(rx_url(care.pid), headers=care.ct.headers)
    assert r.json() == []


async def test_only_managing_caretaker_can_use_prescriptions(client, care, account, make_patient, upload, suggest):
    rx = await upload(care.ct, care.pid)
    other = await account("caretaker")
    for who in (care.guardian, care.me, other):
        await upload(who, care.pid, expect=403)
        assert (await client.get(rx_url(care.pid), headers=who.headers)).status_code == 403
        assert (await client.get(f"{rx_url(care.pid)}/{rx['id']}/image", headers=who.headers)).status_code == 403
        await suggest(who, care.pid, rx["id"], expect=403)
    assert (await client.get(f"{rx_url(care.pid)}/{rx['id']}/image")).status_code == 401

    # Another caretaker's patient: the record is not reachable through their patient id
    other_patient = await make_patient(other)
    r = await client.get(f"{rx_url(other_patient['id'])}/{rx['id']}", headers=other.headers)
    assert r.status_code == 404
    r = await client.get(f"{rx_url(other_patient['id'])}/{rx['id']}/image", headers=other.headers)
    assert r.status_code == 404


# ---------------------------------------------------------------- OCR suggestion


async def test_suggestion_reads_selected_crop_and_saves_no_medication(client, care, upload, suggest):
    rx = await upload(care.ct, care.pid)
    s1 = await suggest(care.ct, care.pid, rx["id"], NEUROLIN_BOX)
    assert s1["suggested_name"] == "Neurolin" and s1["status"] == "pending"
    assert 0 < s1["confidence"] <= 1 and "suggestion" in s1["notice"]
    s2 = await suggest(care.ct, care.pid, rx["id"], DEXTER_BOX)
    assert s2["suggested_name"] == "Dexter"
    assert await med_count(care.pid) == 0  # OCR alone never creates medications

    got = (await client.get(f"{rx_url(care.pid)}/{rx['id']}", headers=care.ct.headers)).json()
    assert [e["id"] for e in got["extractions"]] == [s1["id"], s2["id"]] and got["confirmed_count"] == 0


async def test_blank_crop_is_low_confidence(care, upload, suggest):
    rx = await upload(care.ct, care.pid)
    s = await suggest(care.ct, care.pid, rx["id"], {"x": 10, "y": 600, "width": 200, "height": 80})
    assert s["low_confidence"] is True


async def test_crop_must_be_inside_the_image(care, upload, suggest):
    rx = await upload(care.ct, care.pid)
    await suggest(care.ct, care.pid, rx["id"], {"x": 800, "y": 10, "width": 200, "height": 50}, expect=422)
    await suggest(care.ct, care.pid, rx["id"], {"x": -1, "y": 10, "width": 50, "height": 50}, expect=422)
    await suggest(care.ct, care.pid, rx["id"], {"x": 0, "y": 0, "width": 2, "height": 2}, expect=422)


# ---------------------------------------------------------------- confirmation


async def test_confirm_creates_medication_and_schedule_once(client, care, upload, suggest):
    rx = await upload(care.ct, care.pid)
    s = await suggest(care.ct, care.pid, rx["id"])
    url = f"{rx_url(care.pid)}/{rx['id']}/extractions/{s['id']}/confirm"
    r = await client.post(url, json=confirm_body(), headers=care.ct.headers)
    assert r.status_code == 201, r.text
    out = r.json()
    med, sch, ex = out["medication"], out["schedule"], out["extraction"]
    assert med["source"] == "prescription" and med["name"] == "Neurolin" and med["strength"] == "10 mg"
    assert sch["times"] == ["08:00", "20:00"] and sch["start_date"] == "2026-12-01"
    assert ex["status"] == "confirmed" and ex["name_corrected"] is False and ex["total_doses"] == 20
    assert ex["medication_id"] == med["id"]

    again = await client.post(url, json=confirm_body(), headers=care.ct.headers)
    assert again.status_code == 409
    assert await med_count(care.pid) == 1
    log = await AuditLog.find_one(AuditLog.action == "prescription.medication_confirmed")
    assert log.after["suggested"] == "Neurolin" and log.after["confirmations"] == ALL_CONFIRMED
    got = (await client.get(f"{rx_url(care.pid)}/{rx['id']}", headers=care.ct.headers)).json()
    assert got["confirmed_count"] == 1


async def test_corrected_name_is_recorded(client, care, upload, suggest):
    rx = await upload(care.ct, care.pid)
    s = await suggest(care.ct, care.pid, rx["id"], DEXTER_BOX)
    body = confirm_body(medication=med_payload(name="Dexter Plus", strength=None, start_date="2026-12-01"),
                        total_doses=None)
    r = await client.post(f"{rx_url(care.pid)}/{rx['id']}/extractions/{s['id']}/confirm",
                          json=body, headers=care.ct.headers)
    assert r.status_code == 201, r.text
    assert r.json()["extraction"]["name_corrected"] is True
    assert r.json()["extraction"]["confirmed_name"] == "Dexter Plus"


@pytest.mark.parametrize("missing", ["name", "strength", "form", "dose", "frequency", "instructions", "dates", "total_doses"])
async def test_every_confirmation_is_required(client, care, upload, suggest, missing):
    rx = await upload(care.ct, care.pid)
    s = await suggest(care.ct, care.pid, rx["id"])
    conf = dict(ALL_CONFIRMED)
    conf[missing] = False
    r = await client.post(f"{rx_url(care.pid)}/{rx['id']}/extractions/{s['id']}/confirm",
                          json=confirm_body(confirmations=conf), headers=care.ct.headers)
    assert r.status_code == 422
    conf.pop(missing)
    r = await client.post(f"{rx_url(care.pid)}/{rx['id']}/extractions/{s['id']}/confirm",
                          json=confirm_body(confirmations=conf), headers=care.ct.headers)
    assert r.status_code == 422
    assert await med_count(care.pid) == 0


async def test_required_fields_are_never_filled_in(client, care, upload, suggest):
    rx = await upload(care.ct, care.pid)
    s = await suggest(care.ct, care.pid, rx["id"])
    url = f"{rx_url(care.pid)}/{rx['id']}/extractions/{s['id']}/confirm"
    for field in ("dose_amount", "dose_unit", "form", "route", "start_date"):
        med = med_payload(name="Neurolin")
        med.pop(field)
        r = await client.post(url, json=confirm_body(medication=med), headers=care.ct.headers)
        assert r.status_code == 422, field
    r = await client.post(url, json=confirm_body(schedule={"days_of_week": [0]}), headers=care.ct.headers)
    assert r.status_code == 422
    assert await med_count(care.pid) == 0


async def test_failed_confirm_leaves_nothing_behind(client, care, upload, suggest, add_med):
    rx = await upload(care.ct, care.pid)
    s = await suggest(care.ct, care.pid, rx["id"])
    url = f"{rx_url(care.pid)}/{rx['id']}/extractions/{s['id']}/confirm"
    # Schedule ends after the medication's end date -> rejected before anything is written
    body = confirm_body(medication=med_payload(name="Neurolin", start_date="2026-12-01", end_date="2026-12-10"),
                        schedule={"times": ["08:00"], "days_of_week": [0], "end_date": "2026-12-31"})
    assert (await client.post(url, json=body, headers=care.ct.headers)).status_code == 422
    # Duplicate of an existing active medication -> 409
    await add_med(care.ct, care.pid, name="Neurolin", strength="10 mg")
    assert (await client.post(url, json=confirm_body(), headers=care.ct.headers)).status_code == 409
    assert await med_count(care.pid) == 1
    assert await Schedule.find_all().count() == 0
    e = await PrescriptionExtraction.get(s["id"])
    assert e.status.value == "pending"  # can still be corrected and confirmed


async def test_discard_and_cross_prescription_ids(client, care, upload, suggest):
    rx1 = await upload(care.ct, care.pid)
    rx2 = await upload(care.ct, care.pid)
    s = await suggest(care.ct, care.pid, rx1["id"])
    # Extraction of rx1 is not reachable through rx2
    r = await client.post(f"{rx_url(care.pid)}/{rx2['id']}/extractions/{s['id']}/discard", headers=care.ct.headers)
    assert r.status_code == 404
    r = await client.post(f"{rx_url(care.pid)}/{rx1['id']}/extractions/{s['id']}/discard", headers=care.ct.headers)
    assert r.status_code == 200 and r.json()["status"] == "discarded"
    r = await client.post(f"{rx_url(care.pid)}/{rx1['id']}/extractions/{s['id']}/confirm",
                          json=confirm_body(), headers=care.ct.headers)
    assert r.status_code == 409
    assert await med_count(care.pid) == 0


async def test_guardian_cannot_confirm(client, care, upload, suggest):
    rx = await upload(care.ct, care.pid)
    s = await suggest(care.ct, care.pid, rx["id"])
    for who in (care.guardian, care.me):
        r = await client.post(f"{rx_url(care.pid)}/{rx['id']}/extractions/{s['id']}/confirm",
                              json=confirm_body(), headers=who.headers)
        assert r.status_code == 403
    assert await med_count(care.pid) == 0


async def test_expected_count_and_archive(client, care, upload, suggest):
    rx = await upload(care.ct, care.pid)
    url = f"{rx_url(care.pid)}/{rx['id']}"
    r = await client.patch(url, json={"expected_medicine_count": 3}, headers=care.ct.headers)
    assert r.status_code == 200 and r.json()["expected_medicine_count"] == 3
    assert (await client.patch(url, json={"expected_medicine_count": 0}, headers=care.ct.headers)).status_code == 422
    assert (await client.patch(url, json={"status": "archived"}, headers=care.ct.headers)).status_code == 200
    await suggest(care.ct, care.pid, rx["id"], expect=409)
    assert (await client.patch(url, json={"expected_medicine_count": 2}, headers=care.guardian.headers)).status_code == 403
