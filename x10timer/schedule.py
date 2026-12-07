"""When an event is due. The PC clock is the time base, not the CM11A clock."""

from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta

from x10timer.sun import sun_local

ALL_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri")
WEEKENDS = ("sat", "sun")
DAY_LABELS = {
    "mon": "Mon",
    "tue": "Tue",
    "wed": "Wed",
    "thu": "Thu",
    "fri": "Fri",
    "sat": "Sat",
    "sun": "Sun",
}
DAY_INDEX = {name: index for index, name in enumerate(ALL_DAYS)}


def coordinates(settings: dict) -> tuple[float, float] | None:
    try:
        lat = float(str(settings.get("latitude", "")).strip())
        lon = float(str(settings.get("longitude", "")).strip())
    except (TypeError, ValueError):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    return lat, lon


def security_offset_minutes(event_id: str, day: date, window: int) -> int:
    """Stable minute offset for one event on one date.

    Restarting the program must not roll a new time, or a security event
    could fire twice. The MT14A moved the event inside the programmed hour;
    the default window of 30 minutes does the same.
    """
    span = int(window)
    if span <= 0:
        return 0
    if span > 180:
        span = 180
    digest = hashlib.sha256(f"{event_id}:{day.isoformat()}".encode("utf-8")).digest()
    slot = int.from_bytes(digest[:4], "little") % (span * 2 + 1)
    return slot - span


def _local_day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime(day.year, day.month, day.day, 0, 0, 0).astimezone()
    return start, start + timedelta(days=1)


def parse_clock(value: str) -> tuple[int, int]:
    text = str(value).strip()
    hour_text, minute_text = text.split(":")
    hour = int(hour_text)
    minute = int(minute_text)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError
    return hour, minute


def resolve_target(event: dict, day: date, coords: tuple[float, float] | None) -> datetime | None:
    """Local time this event should fire on ``day``, or None if it cannot."""
    when = event.get("when", "clock")
    if when == "clock":
        try:
            hour, minute = parse_clock(event.get("time", ""))
        except (TypeError, ValueError):
            return None
        target = datetime(day.year, day.month, day.day, hour, minute, 0).astimezone()
    elif when in ("sunrise", "sunset"):
        if coords is None:
            return None
        moment = sun_local(coords[0], coords[1], day, rise=(when == "sunrise"))
        if moment is None:
            return None
        target = moment + timedelta(minutes=int(event.get("offset_minutes") or 0))
        target = target.replace(second=0, microsecond=0)
    else:
        return None

    if event.get("mode") == "security":
        offset = security_offset_minutes(event["id"], day, int(event.get("security_minutes") or 0))
        target = target + timedelta(minutes=offset)

    start, end = _local_day_bounds(day)
    if target < start:
        target = start
    if target >= end:
        target = end - timedelta(minutes=1)
    return target


def _selected_days(event: dict) -> set[str]:
    return {str(day) for day in event.get("days") or []}


def event_runs_on(event: dict, day: date) -> bool:
    if not event.get("enabled", True):
        return False
    name = ALL_DAYS[day.weekday()]
    return name in _selected_days(event)


def due_events(data: dict, now: datetime) -> list[dict]:
    """Events whose fire time has arrived and is still inside the grace window.

    Grace is how late a send may be. A reboot a minute after the event still
    catches it. A PC that was off for an hour does not turn lights on late.
    """
    if now.tzinfo is None:
        now = now.astimezone()
    grace = int(data.get("settings", {}).get("grace_seconds") or 180)
    grace = max(0, min(grace, 3600))
    coords = coordinates(data.get("settings", {}))
    devices = {item["id"]: item for item in data.get("devices", [])}
    found = []
    today = now.date()
    for event in data.get("events", []):
        device = devices.get(event.get("device_id"))
        if device is None or not event_runs_on(event, today):
            continue
        target = resolve_target(event, today, coords)
        if target is None:
            continue
        if target <= now <= target + timedelta(seconds=grace):
            found.append({"event": event, "device": device, "target": target})
    return found


def upcoming(data: dict, now: datetime, days_ahead: int = 8) -> dict | None:
    """Soonest enabled fire after ``now``, for the status line."""
    if now.tzinfo is None:
        now = now.astimezone()
    coords = coordinates(data.get("settings", {}))
    devices = {item["id"]: item for item in data.get("devices", [])}
    best: dict | None = None
    for offset in range(days_ahead + 1):
        day = now.date() + timedelta(days=offset)
        for event in data.get("events", []):
            device = devices.get(event.get("device_id"))
            if device is None or not event_runs_on(event, day):
                continue
            target = resolve_target(event, day, coords)
            if target is None or target <= now:
                continue
            if best is None or target < best["target"]:
                best = {"event": event, "device": device, "target": target}
    return best


def describe_days(days: list[str]) -> str:
    selected = set(days or [])
    if selected == set(ALL_DAYS):
        return "Every day"
    if selected == set(WEEKDAYS):
        return "Weekdays"
    if selected == set(WEEKENDS):
        return "Weekends"
    return " ".join(DAY_LABELS[name] for name in ALL_DAYS if name in selected) or "No days"


def describe_when(event: dict) -> str:
    if event.get("when") == "clock":
        return str(event.get("time") or "")
    offset = int(event.get("offset_minutes") or 0)
    return f"{event.get('when')} {offset:+d} min"


def describe_mode(event: dict) -> str:
    mode = event.get("mode")
    if mode == "once":
        return "Once"
    if mode == "security":
        return f"Security ±{int(event.get('security_minutes') or 0)}m"
    return "Daily"


def format_upcoming(now: datetime, item: dict) -> str:
    target = item["target"]
    name = item["device"].get("name") or "Module"
    action = str(item["event"].get("action") or "").upper()
    if target.date() == now.date():
        when = target.strftime("%H:%M")
    else:
        when = target.strftime("%a %H:%M")
    return f"Next: {name} {action} at {when}"
