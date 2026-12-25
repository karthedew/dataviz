"""UTC boundaries shared by the application, the editor and notebook readers."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


def duration(text: str) -> timedelta:
    """Read "5m", "3h" or "7d"."""
    match = re.fullmatch(r"([1-9][0-9]*)([smhd])", text) if type(text) is str else None
    if not match:
        raise ValueError(f'{text!r} is not a duration such as "5m", "3h" or "7d"')
    unit = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}[match[2]]
    return timedelta(**{unit: int(match[1])})


def _utc(value):
    try:
        stamp = datetime.fromisoformat(value) if isinstance(value, str) else value
        if not isinstance(stamp, datetime) or stamp.tzinfo is None:
            raise ValueError
        stamp = stamp.astimezone(UTC)
    except (ValueError, OverflowError) as exc:
        raise ValueError("Use an ISO date and time with a UTC offset.") from exc
    if stamp.second or stamp.microsecond:
        raise ValueError("Select whole UTC minutes.")
    return stamp


def parse_interval(start: str, end: str) -> tuple[datetime, datetime]:
    """Normalize an inclusive start and exclusive end, without rounding."""
    left, right = _utc(start), _utc(end)
    if left >= right:
        raise ValueError("Choose an end after the start.")
    return left, right


def stamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="minutes").replace("+00:00", "Z")


def state_interval(values) -> tuple[datetime, datetime] | None:
    if "from" not in values and "to" not in values:
        return None
    if "window" in values:
        raise ValueError("Choose either a window or a from/to interval.")
    if "from" not in values or "to" not in values:
        raise ValueError("Specify both from and to.")
    return parse_interval(values["from"], values["to"])


@dataclass(frozen=True)
class Calendar:
    """Allowed dates for a shared time control, independent of any data engine."""

    start: datetime
    end: datetime

    @classmethod
    def create(cls, start, end, options):
        bounds = cls(*parse_interval(start, end))
        for option in options:
            span = duration(option)
            if span % timedelta(minutes=1) or span > bounds.end - bounds.start:
                raise ValueError(
                    f"Preset {option} must fit the calendar in whole minutes"
                )
        return bounds

    def interval(self, values):
        if interval := state_interval(values):
            start, end = interval
            if start < self.start or end > self.end:
                raise ValueError("Choose a range within the available dates.")
            return start, end
        return self.end - duration(values["window"]), self.end
