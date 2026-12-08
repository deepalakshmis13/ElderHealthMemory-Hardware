"""Phase 8: mood check-ins, journal, activities, help requests and concern indicators.

Access (server-side):
- Patient's own account (membership role `self`): writes moods, journal, activities, help
  requests; reads and edits/deletes its own journal entries.
- Managing caretaker: reads moods (with notes), journal entries the patient shared with the
  caretaker or the care team, the overview and the concern indicators, and marks them reviewed.
- Guardian: moods (values only, no notes) with `view_mood`; journal entries shared with the
  care team with `view_journal`. Guardians never see concern indicators here (Phase 6 decides
  how they are told).
- Nobody else.

Concern indicators are transparent rules for human attention, never a diagnosis:
  W1  3 or more low moods (1-2) in the last 5 check-ins
  W2  no check-in, journal or activity for 3+ days after a regular habit
      (5+ check-ins in the 14 days before the silence)
  W3  2 or more missed medicine doses in the last 24 hours
  HELP  the patient pressed "I need to talk to someone" (urgent)
"""

import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from beanie import PydanticObjectId
from fastapi import UploadFile, status
from pymongo.errors import DuplicateKeyError

from app.core.errors import AppError
from app.core.permissions import membership_allows, require_patient_permission
from app.core.time import utcnow
from app.models.dose import DoseRecord, DoseStatus
from app.models.patient import Patient
from app.models.patient_membership import MembershipRole, PatientMembership, Permission
from app.models.user import User
from app.models.wellbeing import (
    ActivityType,
    Evidence,
    FlagSeverity,
    FlagStatus,
    JournalEntry,
    JournalVisibility,
    MoodCheckin,
    TranscriptSource,
    WellbeingActivity,
    WellbeingFlag,
)
from app.schemas.wellbeing import (
    ActivityIn,
    DayMood,
    FlagOut,
    HelpIn,
    HelpResult,
    JournalOut,
    JournalUpdate,
    MoodIn,
    MoodOut,
    MoodResult,
    OverviewOut,
    ReviewIn,
    TodayOut,
)
from app.services import alert_service, audio, audit, storage
from app.services import wellbeing_content as content

logger = logging.getLogger(__name__)

JOURNAL_MAX_SECONDS = 120.0
JOURNAL_UPLOAD_MAX_BYTES = 8 * 1024 * 1024
JOURNAL_TEXT_MAX = 5000


def _err(code: int, error: str, message: str) -> AppError:
    return AppError(code, error, message)


def _forbidden(message: str = "You do not have access to this patient") -> AppError:
    return _err(status.HTTP_403_FORBIDDEN, "forbidden", message)


async def _patient(pid: PydanticObjectId) -> Patient:
    p = await Patient.get(pid)
    if p is None:
        raise _forbidden()
    return p


def _today(p: Patient, now: datetime | None = None) -> date:
    return (now or utcnow()).astimezone(ZoneInfo(p.timezone)).date()


async def _self_only(user: User, pid: PydanticObjectId) -> PatientMembership:
    m = await require_patient_permission(user, pid, Permission.VIEW_MOOD)
    if m.role != MembershipRole.SELF:
        raise _forbidden("Only the patient can do this from their own account.")
    return m


def _is_manager(m: PatientMembership) -> bool:
    return membership_allows(m, Permission.MANAGE)


def _visible_levels(m: PatientMembership) -> list[str] | None:
    """Journal visibility levels this member may read; None = all (the patient)."""
    if m.role == MembershipRole.SELF:
        return None
    if _is_manager(m):
        return [JournalVisibility.CARETAKER.value, JournalVisibility.CARE_TEAM.value]
    if membership_allows(m, Permission.VIEW_JOURNAL):
        return [JournalVisibility.CARE_TEAM.value]
    return []


# ---------------------------------------------------------------- today / moods


async def today(user: User, pid: PydanticObjectId) -> TodayOut:
    await _self_only(user, pid)
    p = await _patient(pid)
    day = _today(p)
    m = await MoodCheckin.find_one(MoodCheckin.patient_id == pid, MoodCheckin.local_date == day)
    return TodayOut(local_date=day, message=content.message_for(day, str(pid)),
                    mood_today=MoodOut.build(m, content.MOOD_LABELS[m.mood], True) if m else None,
                    breathing=content.BREATHING_EXERCISES, help_contacts=content.HELP_CONTACTS,
                    disclaimer=content.DISCLAIMER)


async def check_in(user: User, pid: PydanticObjectId, data: MoodIn) -> MoodResult:
    await _self_only(user, pid)
    p = await _patient(pid)
    day = _today(p)
    now = utcnow()
    m = await MoodCheckin.find_one(MoodCheckin.patient_id == pid, MoodCheckin.local_date == day)
    if m is None:
        try:
            m = MoodCheckin(patient_id=pid, local_date=day, mood=data.mood, note=data.note, created_by=user.id)  # type: ignore[arg-type]
            await m.insert()
        except DuplicateKeyError:  # two taps at the same moment: update the one that won
            m = await MoodCheckin.find_one(MoodCheckin.patient_id == pid, MoodCheckin.local_date == day)
    if m is not None and (m.mood, m.note) != (data.mood, data.note):
        m.mood, m.note, m.updated_at = data.mood, data.note, now
        await m.save()
    await evaluate_rules(pid)
    return MoodResult(checkin=MoodOut.build(m, content.MOOD_LABELS[m.mood], True),  # type: ignore[union-attr]
                      reply=content.MOOD_REPLIES[data.mood], message=content.message_for(day, str(pid)))


async def list_moods(user: User, pid: PydanticObjectId, days: int = 30) -> list[MoodOut]:
    m = await require_patient_permission(user, pid, Permission.VIEW_MOOD)
    p = await _patient(pid)
    since = _today(p) - timedelta(days=days - 1)
    rows = await MoodCheckin.find(MoodCheckin.patient_id == pid, MoodCheckin.local_date >= since
                                  ).sort("-local_date").to_list()
    show_note = m.role == MembershipRole.SELF or _is_manager(m)
    return [MoodOut.build(r, content.MOOD_LABELS[r.mood], show_note) for r in rows]


# ---------------------------------------------------------------- journal


async def create_journal(user: User, pid: PydanticObjectId, text: str, visibility: str, transcript_source: str,
                         file: UploadFile | None) -> JournalOut:
    await _self_only(user, pid)
    text = (text or "").strip()
    try:
        vis = JournalVisibility(visibility or "private")
        src = TranscriptSource(transcript_source or "typed")
    except ValueError as exc:
        raise _err(422, "validation_error", "Unknown sharing or transcript option.") from exc
    if len(text) > JOURNAL_TEXT_MAX:
        raise _err(422, "validation_error", f"Please keep an entry under {JOURNAL_TEXT_MAX} characters.")
    clip = None
    raw = b""
    if file is not None:
        raw = await file.read(JOURNAL_UPLOAD_MAX_BYTES + 1)
        if len(raw) > JOURNAL_UPLOAD_MAX_BYTES:
            raise _err(status.HTTP_413_CONTENT_TOO_LARGE, "file_too_large", "The recording is too large.")
        if raw:
            try:
                clip = audio.to_device_clip(raw, max_seconds=JOURNAL_MAX_SECONDS)
            except audio.AudioError as exc:
                raise _err(422, "invalid_audio", str(exc)) from exc
    if not text and clip is None:
        raise _err(422, "validation_error", "Write something or record your voice before saving.")
    eid = PydanticObjectId()
    key = None
    if clip is not None:
        key = f"patients/{pid}/journal/{eid}.wav"
        storage.save_bytes(key, clip.wav)
    e = JournalEntry(id=eid, patient_id=pid, author_id=user.id, text=text, transcript_source=src,  # type: ignore[arg-type]
                     visibility=vis, audio_key=key, audio_duration_s=clip.duration_s if clip else None)
    await e.insert()
    await audit.record(actor_id=user.id, action="journal.created", target_type="journal_entry",  # type: ignore[arg-type]
                       target_id=e.id, patient_id=pid,  # type: ignore[arg-type]
                       after={"visibility": vis.value, "has_audio": bool(key), "transcript_source": src.value})
    return JournalOut.build(e, user.id)


async def list_journal(user: User, pid: PydanticObjectId) -> list[JournalOut]:
    m = await _member_for_journal(user, pid)
    levels = _visible_levels(m)
    q = [JournalEntry.patient_id == pid, JournalEntry.deleted == False]  # noqa: E712
    rows = await JournalEntry.find(*q).sort("-created_at").limit(200).to_list()
    if levels is not None:
        rows = [r for r in rows if r.visibility.value in levels]
    return [JournalOut.build(r, user.id) for r in rows]


async def _member_for_journal(user: User, pid: PydanticObjectId) -> PatientMembership:
    m = await require_patient_permission(user, pid, Permission.VIEW_JOURNAL)
    return m


async def _readable_entry(user: User, pid: PydanticObjectId, eid: PydanticObjectId) -> JournalEntry:
    m = await _member_for_journal(user, pid)
    e = await JournalEntry.get(eid)
    levels = _visible_levels(m)
    if e is None or e.patient_id != pid or e.deleted or (levels is not None and e.visibility.value not in levels):
        raise _err(404, "journal_not_found", "Journal entry not found.")
    return e


async def _own_entry(user: User, pid: PydanticObjectId, eid: PydanticObjectId) -> JournalEntry:
    await _self_only(user, pid)
    e = await JournalEntry.get(eid)
    if e is None or e.patient_id != pid or e.deleted or e.author_id != user.id:
        raise _err(404, "journal_not_found", "Journal entry not found.")
    return e


async def journal_audio(user: User, pid: PydanticObjectId, eid: PydanticObjectId) -> bytes:
    e = await _readable_entry(user, pid, eid)
    if not e.audio_key:
        raise _err(404, "no_audio", "This entry has no recording.")
    return storage.read_bytes(e.audio_key)


async def update_journal(user: User, pid: PydanticObjectId, eid: PydanticObjectId, data: JournalUpdate) -> JournalOut:
    e = await _own_entry(user, pid, eid)
    changes = data.model_dump(exclude_unset=True)
    if "text" in changes:
        text = (changes["text"] or "").strip()
        if not text and not e.audio_key:
            raise _err(422, "validation_error", "An entry without a recording needs some text.")
        e.text = text
    if changes.get("visibility") is not None:
        e.visibility = JournalVisibility(changes["visibility"])
    e.updated_at = utcnow()
    await e.save()
    await audit.record(actor_id=user.id, action="journal.updated", target_type="journal_entry",  # type: ignore[arg-type]
                       target_id=e.id, patient_id=pid, after={"visibility": e.visibility.value})  # type: ignore[arg-type]
    return JournalOut.build(e, user.id)


async def delete_journal(user: User, pid: PydanticObjectId, eid: PydanticObjectId) -> None:
    e = await _own_entry(user, pid, eid)
    if e.audio_key:
        storage.delete(e.audio_key)
    e.deleted, e.text, e.audio_key, e.updated_at = True, "", None, utcnow()
    await e.save()
    await audit.record(actor_id=user.id, action="journal.deleted", target_type="journal_entry",  # type: ignore[arg-type]
                       target_id=e.id, patient_id=pid)  # type: ignore[arg-type]


# ---------------------------------------------------------------- activities / help


async def log_activity(user: User, pid: PydanticObjectId, data: ActivityIn) -> dict:
    await _self_only(user, pid)
    a = WellbeingActivity(patient_id=pid, type=data.type, duration_s=data.duration_s)
    await a.insert()
    return {"id": str(a.id), "type": a.type.value}


async def help_request(user: User, pid: PydanticObjectId, data: HelpIn) -> HelpResult:
    await _self_only(user, pid)
    p = await _patient(pid)
    now = utcnow()
    local = now.astimezone(ZoneInfo(p.timezone))
    detail = f"Asked for help on {local:%d %b %Y at %H:%M}" + (f': "{data.note}"' if data.note else "")
    await _raise_flag(pid, "HELP", FlagSeverity.URGENT,
                      "Asked to talk to someone",
                      f"{_first(p)} pressed “I need to talk to someone”. Please contact them soon. "
                      "If they may be in danger, call 112.",
                      [Evidence(kind="help_request", date=local.date().isoformat(), detail=detail)],
                      evidence_key=f"help:{now.isoformat()}")
    await audit.record(actor_id=user.id, action="wellbeing.help_requested", target_type="patient",  # type: ignore[arg-type]
                       target_id=pid, patient_id=pid)
    return HelpResult(message="Your caretaker will see your request as an urgent alert in the app. "
                              "If you need someone right now, call one of these numbers.",
                      help_contacts=content.HELP_CONTACTS)


# ---------------------------------------------------------------- concern indicators


def _first(p: Patient) -> str:
    return p.preferred_name or p.full_name.split(" ")[0]


async def _raise_flag(pid: PydanticObjectId, rule: str, severity: FlagSeverity, title: str, explanation: str,
                      evidence: list[Evidence], evidence_key: str) -> None:
    if rule != "HELP" and await WellbeingFlag.find_one(WellbeingFlag.patient_id == pid, WellbeingFlag.rule_id == rule,
                                                       WellbeingFlag.status == FlagStatus.OPEN):
        return  # one open prompt per rule is enough; a new one can appear after it is reviewed
    flag = WellbeingFlag(patient_id=pid, rule_id=rule, severity=severity, title=title, explanation=explanation,
                         evidence=evidence, evidence_key=evidence_key)
    try:
        await flag.insert()
        logger.info("wellbeing flag raised rule=%s patient=%s", rule, pid)
    except DuplicateKeyError:
        return  # this exact situation was already flagged (open or reviewed)
    await alert_service.from_wellbeing_flag(flag)  # Phase 6: shows in the caretaker's alerts too


async def evaluate_rules(pid: PydanticObjectId, now: datetime | None = None) -> None:
    now = now or utcnow()
    p = await _patient(pid)
    name = _first(p)
    today_local = _today(p, now)
    moods = await MoodCheckin.find(MoodCheckin.patient_id == pid).sort("-local_date").limit(30).to_list()

    # W1: 3+ low moods in the last 5 check-ins
    last5 = moods[:5]
    low = [m for m in last5 if m.mood <= 2]
    if len(low) >= 3:
        await _raise_flag(
            pid, "W1", FlagSeverity.ATTENTION, "Several low moods",
            f"{name} chose a low mood in {len(low)} of the last {len(last5)} check-ins. This is not a diagnosis. "
            "A friendly call or visit may help. If they seem unsafe, use the help numbers.",
            [Evidence(kind="mood", ref_id=str(m.id), date=m.local_date.isoformat(),
                      detail=f"{content.MOOD_LABELS[m.mood]} ({m.mood}/5)") for m in low],
            evidence_key="w1:" + ",".join(sorted(str(m.id) for m in low)),
        )

    # W2: silence for 3+ days after a regular habit
    last_journal = await JournalEntry.find(JournalEntry.patient_id == pid).sort("-created_at").first_or_none()
    last_act = await WellbeingActivity.find(WellbeingActivity.patient_id == pid).sort("-completed_at").first_or_none()
    tz = ZoneInfo(p.timezone)
    candidates = [m.local_date for m in moods[:1]]
    candidates += [x.astimezone(tz).date() for x in
                   ((last_journal.created_at if last_journal else None), (last_act.completed_at if last_act else None)) if x]
    if candidates:
        last_day = max(candidates)
        gap = (today_local - last_day).days
        habit = sum(1 for m in moods if last_day - timedelta(days=14) < m.local_date <= last_day)
        if gap >= 3 and habit >= 5:
            await _raise_flag(
                pid, "W2", FlagSeverity.ATTENTION, "Quiet for a few days",
                f"{name} usually checks in (it happened {habit} times in the two weeks before {last_day:%d %b}), "
                f"but there has been no check-in, journal entry or activity for {gap} days. "
                "This may be nothing; a short call can confirm they are well.",
                [Evidence(kind="last_activity", date=last_day.isoformat(), detail=f"Last activity on {last_day:%d %b %Y}")],
                evidence_key=f"w2:{last_day.isoformat()}",
            )

    # W3: 2+ missed doses in the last 24 h
    missed = await DoseRecord.find(DoseRecord.patient_id == pid, DoseRecord.status == DoseStatus.MISSED,
                                   DoseRecord.scheduled_at >= now - timedelta(hours=24)).sort("+scheduled_at").to_list()
    if len(missed) >= 2:
        await _raise_flag(
            pid, "W3", FlagSeverity.ATTENTION, "Missed medicines",
            f"{len(missed)} medicine doses were marked missed in the last 24 hours. Missed doses can be a sign "
            f"that {name} needs some extra support today.",
            [Evidence(kind="dose", ref_id=str(d.id), date=d.local_date.isoformat(),
                      detail=f"{d.medication_name} at {d.local_time}") for d in missed],
            evidence_key="w3:" + ",".join(sorted(str(d.id) for d in missed)),
        )


async def review_flag(user: User, pid: PydanticObjectId, fid: PydanticObjectId, data: ReviewIn) -> FlagOut:
    await require_patient_permission(user, pid, Permission.MANAGE)
    f = await WellbeingFlag.get(fid)
    if f is None or f.patient_id != pid:
        raise _err(404, "flag_not_found", "Not found.")
    if f.status == FlagStatus.REVIEWED:
        raise _err(409, "already_reviewed", "This was already marked as reviewed.")
    f.status, f.reviewed_by, f.reviewed_at, f.review_note = FlagStatus.REVIEWED, user.id, utcnow(), data.note
    f.updated_at = utcnow()
    await f.save()
    await alert_service.on_flag_reviewed(f, user, data.note)
    await audit.record(actor_id=user.id, action="wellbeing.flag_reviewed", target_type="wellbeing_flag",  # type: ignore[arg-type]
                       target_id=f.id, patient_id=pid, after={"note": data.note})  # type: ignore[arg-type]
    return FlagOut.build(f)


# ---------------------------------------------------------------- overview


async def overview(user: User, pid: PydanticObjectId) -> OverviewOut:
    m = await require_patient_permission(user, pid, Permission.VIEW_MOOD)
    p = await _patient(pid)
    manager = _is_manager(m)
    if manager:
        await evaluate_rules(pid)  # time-based rules (W2, W3) are checked when the caretaker looks
    today_local = _today(p)
    start = today_local - timedelta(days=13)
    moods = {x.local_date: x.mood for x in await MoodCheckin.find(
        MoodCheckin.patient_id == pid, MoodCheckin.local_date >= start).to_list()}
    days = [DayMood(local_date=start + timedelta(days=i), mood=moods.get(start + timedelta(days=i))) for i in range(14)]
    last7 = [d.mood for d in days[-7:] if d.mood is not None]
    week_ago = utcnow() - timedelta(days=7)
    acts = await WellbeingActivity.find(WellbeingActivity.patient_id == pid,
                                        WellbeingActivity.completed_at >= week_ago).to_list()
    last = await MoodCheckin.find(MoodCheckin.patient_id == pid).sort("-local_date").first_or_none()
    levels = _visible_levels(m) if membership_allows(m, Permission.VIEW_JOURNAL) else []
    jq = {"patient_id": pid, "deleted": False}
    if levels is not None:
        jq["visibility"] = {"$in": levels}
    shared = await JournalEntry.get_pymongo_collection().count_documents(jq)
    flags = []
    if manager:
        rows = await WellbeingFlag.find(WellbeingFlag.patient_id == pid).sort("-created_at").limit(50).to_list()
        rows.sort(key=lambda f: (f.status != FlagStatus.OPEN, f.severity != FlagSeverity.URGENT))
        flags = [FlagOut.build(f) for f in rows]
    return OverviewOut(
        days=days, average_7d=round(sum(last7) / len(last7), 1) if last7 else None, checkins_7d=len(last7),
        last_checkin_date=last.local_date if last else None,
        breathing_7d=sum(1 for a in acts if a.type == ActivityType.BREATHING),
        messages_7d=sum(1 for a in acts if a.type == ActivityType.MESSAGE),
        journal_shared_count=shared, flags=flags, flags_visible=manager, disclaimer=content.DISCLAIMER,
    )

