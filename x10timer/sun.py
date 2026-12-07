"""Sunrise and sunset for shack schedules.

This is the standard National Almanac approximation (the one published by
Ed Williams from the US Naval Observatory worksheet). It is within about a
minute, which is a better time base than an MT14A clock that has drifted.

Latitude is degrees north. Longitude is degrees east, so a US shack is negative.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

OFFICIAL_ZENITH = 90.833


def sun_ut_hours(lat: float, lon: float, day: date, rise: bool) -> float | None:
    """Hours after 00:00 UTC on ``day``. May be slightly negative or past 24.

    The extra range is deliberate. Folding into 0-24 drops a day for summer
    sunsets in the US, which would schedule the light a day early.
    """
    zenith = OFFICIAL_ZENITH
    day_number = day.timetuple().tm_yday
    lng_hour = lon / 15.0
    anchor = 6.0 if rise else 18.0
    t = day_number + ((anchor - lng_hour) / 24.0)

    anomaly = (0.9856 * t) - 3.289
    longitude = (
        anomaly
        + (1.916 * math.sin(math.radians(anomaly)))
        + (0.020 * math.sin(math.radians(2 * anomaly)))
        + 282.634
    )
    longitude %= 360.0

    right_asc = math.degrees(math.atan(0.91764 * math.tan(math.radians(longitude))))
    right_asc %= 360.0
    longitude_quadrant = math.floor(longitude / 90.0) * 90.0
    asc_quadrant = math.floor(right_asc / 90.0) * 90.0
    right_asc = (right_asc + (longitude_quadrant - asc_quadrant)) / 15.0

    sin_dec = 0.39782 * math.sin(math.radians(longitude))
    cos_dec = math.cos(math.asin(sin_dec))
    cos_hour = (
        math.cos(math.radians(zenith)) - (sin_dec * math.sin(math.radians(lat)))
    ) / (cos_dec * math.cos(math.radians(lat)))
    if cos_hour > 1.0 or cos_hour < -1.0:
        return None

    if rise:
        hour_angle = 360.0 - math.degrees(math.acos(cos_hour))
    else:
        hour_angle = math.degrees(math.acos(cos_hour))
    hour_angle /= 15.0

    local_mean = hour_angle + right_asc - (0.06571 * t) - 6.622
    return local_mean - lng_hour


def sun_local(lat: float, lon: float, day: date, rise: bool) -> datetime | None:
    """Sunrise or sunset on the shack PC's local calendar day.

    The almanac result is a UTC clock time and, in a US summer, sunset is
    just after 00:00 UTC on the next date. Try the neighboring UTC dates and
    keep the instant that falls on ``day`` in local time.
    """
    ut_hours = sun_ut_hours(lat, lon, day, rise)
    if ut_hours is None:
        return None
    ut_hours %= 24.0
    matches = []
    for shift in (-1, 0, 1):
        moment = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(days=shift, hours=ut_hours)
        local = moment.astimezone()
        if local.date() == day:
            matches.append(local)
    if not matches:
        moment = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(hours=ut_hours)
        return moment.astimezone()
    matches.sort()
    return matches[0] if rise else matches[-1]
