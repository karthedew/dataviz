"""Shared download and normalization helpers for observation feeds."""

from urllib.request import Request, urlopen


def fetch(url):
    request = Request(url, headers={"User-Agent": "dataviz-science-notebooks/0.1"})
    with urlopen(request, timeout=45) as response:
        return response.read()


def record(time, value, label, lat=None, lon=None, *, platform=None):
    return {
        "time": time.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "lat": lat,
        "lon": lon,
        "value": value,
        "label": label,
        **({"platform": platform} if platform else {}),
    }


def sample(title, agency, source_url, description, variable, unit, rows):
    records = sorted(rows, key=lambda row: row["time"])
    if not records:
        raise ValueError(f"No observations returned for {title}")
    return {
        "title": title,
        "agency": agency,
        "source_url": source_url,
        "description": description,
        "variable": variable,
        "unit": unit,
        "records": records,
    }
