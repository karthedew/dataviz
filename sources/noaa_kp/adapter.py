# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
"""Read the largest Kp column of the SWPC 27-day outlook table."""

from datetime import datetime, timedelta

import numpy as np


def decode(path, meta):
    issued = None
    days, peaks = [], []
    for line in path.read_text().splitlines():
        if line.startswith(":Issued:"):
            issued = datetime.strptime(line, ":Issued: %Y %b %d %H%M UTC")
        elif line.strip() and not line.startswith(("#", ":")):
            year, month, day, _flux, _ap, kp = line.split()
            date = datetime.strptime(f"{year} {month} {day}", "%Y %b %d")
            if days and date != days[-1] + timedelta(days=1):
                raise ValueError("Non-consecutive dates in 27-day outlook")
            if not 0 <= float(kp) <= 9:
                raise ValueError("Invalid planetary Kp")
            days.append(date)
            peaks.append(float(kp))
    if issued is None or len(days) != 27:
        raise ValueError("Expected an issue time and 27 daily Kp maxima")
    return {
        "outlook": {
            "time": np.full(len(days), issued, dtype="datetime64[us]"),
            "day": np.array(days, dtype="datetime64[us]"),
            "kp": np.array(peaks),
        }
    }
