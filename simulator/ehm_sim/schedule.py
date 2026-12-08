"""Work out the day's doses from the schedule RULES in the config, like the firmware does.

The device stores rules, not a list of alarms, so it keeps reminding correctly while
offline for weeks (until a medicine's end date). Times are wall-clock times in the
patient's time zone; the dose_key is identical to the server's:

    dose_key = "<schedule_id>|<local date YYYY-MM-DD>|<HH:MM>"
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class PlannedDose:
    dose_key: str
    schedule_id: str
    medication_id: str
    medication_name: str
    dose_text: str
    instructions: str | None
    local_date: date
    local_time: str
    at: datetime  # aware, UTC
    grace_minutes: int
    voice_recording_id: str | None = None  # Phase 5: family clip for this schedule


def doses_for_day(config: dict, day: date) -> list[PlannedDose]:
    tz = ZoneInfo(config["timezone"])
    out = []
    for s in config.get("schedules", []):
        start = date.fromisoformat(s["start_date"])
        end = date.fromisoformat(s["end_date"]) if s.get("end_date") else None
        if day < start or (end and day > end) or day.weekday() not in s["days_of_week"]:
            continue
        for t in s["times"]:
            hh, mm = (int(x) for x in t.split(":"))
            local = datetime.combine(day, time(hh, mm), tzinfo=tz)
            out.append(PlannedDose(
                dose_key=f"{s['schedule_id']}|{day.isoformat()}|{t}", schedule_id=s["schedule_id"],
                medication_id=s.get("medication_id", ""), medication_name=s["medication_name"],
                dose_text=s["dose_text"], instructions=s.get("instructions"), local_date=day, local_time=t,
                at=local.astimezone(ZoneInfo("UTC")), grace_minutes=s.get("grace_minutes", 60),
                voice_recording_id=s.get("voice_recording_id"),
            ))
    return sorted(out, key=lambda d: d.at)


def doses_between(config: dict, start: datetime, end: datetime) -> list[PlannedDose]:
    tz = ZoneInfo(config["timezone"])
    d, last = start.astimezone(tz).date() - timedelta(days=1), end.astimezone(tz).date()
    out = []
    while d <= last:
        out += [x for x in doses_for_day(config, d) if start <= x.at < end]
        d += timedelta(days=1)
    return out
