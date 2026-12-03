"""Calendar days for Murska Sobota: fixed UTC+1 ("CET"), never summer time.

EU air quality assessment counts days on the UTC+1 clock, and a fixed offset has
no daylight-saving gaps or repeated hours. The Connector's timestamps stay in UTC
(instants); this module only decides which day an instant belongs to and where a
requested day starts and ends.
"""

from datetime import UTC, date, datetime, time, timedelta, timezone

CET = timezone(timedelta(hours=1), "CET")


def to_cet(t: datetime) -> datetime:
    return t.astimezone(CET)


def cet_date(t: datetime) -> date:
    """The calendar day (CET) an instant falls on."""
    return t.astimezone(CET).date()


def day_start(d: date) -> datetime:
    """Midnight CET at the start of `d`, as a UTC instant."""
    return datetime.combine(d, time(0, 0), CET).astimezone(UTC)


def day_end(d: date) -> datetime:
    """The last second of `d` (CET), as a UTC instant."""
    return datetime.combine(d, time(23, 59, 59), CET).astimezone(UTC)
