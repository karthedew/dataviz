# Bring data into a notebook

A study decides where its data comes from. The application and the UI library never
need to know. Each study has one file that reads data:

```text
storage.toml                              where data can be read
phenomenologies/<study>.toml              title, color and Overview products
notebooks/phenomenologies/<study>/
  data.py                                 the only file that reads data
  notebook.py                             controls, calculations and layout
```

## 1. Name the location

Add a table to [storage.toml](../storage.toml). Skip this step if a listed location
already holds the data.

```toml
# A folder, such as an NFS share. The application needs the same mount.
[campaign]
path = "/mnt/campaign"

# A public bucket.
[noaa_goes19]
url = "s3://noaa-goes19"
region = "us-east-1"
credentials = "anonymous"

# A private bucket, here on a storage service of your own.
[archive]
url = "s3://archive/aurora"
endpoint = "https://storage.example.org"
credentials = "env:ARCHIVE"
```

| `credentials` | Where the keys come from |
| --- | --- |
| `"anonymous"` | None are sent |
| `"default"` | The usual `AWS_…` variables |
| `"env:ARCHIVE"` | `ARCHIVE_ACCESS_KEY_ID`, `ARCHIVE_SECRET_ACCESS_KEY` and, if needed, `ARCHIVE_SESSION_TOKEN` |

Never put a key in the file. `constellation-insights validate` rejects unknown fields.

If a container mounts a share somewhere else, set
`CONSTELLATION_INSIGHTS_LOCATION_CAMPAIGN` there to that folder. The
[compose file](../deploy/compose.yaml) mounts no share yet, so add the volume, read-only,
before you deploy a study that needs one.

## 2. Read it in `data.py`

`location(name)` gives four calls. All of them only read.

| Call | Result |
| --- | --- |
| `files("2026/12", match="*.h5")` | Sorted paths below a prefix |
| `open(path)` | A binary file |
| `hdf5(path)` | An `h5py.File`. NetCDF-4 files are HDF5 too |
| `icechunk(prefix)` | An Icechunk repository |

This study reads one HDF5 file per day and only the rows of the chosen range:

```python
"""Read auroral power from the campaign share."""

from datetime import timedelta

import numpy as np
import pandas as pd

from constellation_data.storage.locations import location


def load(start, end):
    """Rows from start up to, but not including, end. Both are UTC datetimes."""
    share, parts = location("campaign"), []
    first, last = start.timestamp(), end.timestamp()
    day = start.date()
    while day <= (end - timedelta(microseconds=1)).date():
        for path in share.files(f"{day:%Y/%m}", match=f"{day:%Y%m%d}*.h5"):
            with share.hdf5(path) as file:
                # Seconds since 1970, in order, so only the needed rows are read.
                a, b = np.searchsorted(file["time"][:], [first, last])
                rows = {
                    name: file[name][a:b] for name in ("time", "lat", "lon", "power")
                }
                parts.append(pd.DataFrame(rows))
        day += timedelta(days=1)
    columns = ["time", "lat", "lon", "power"]
    rows = (
        pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=columns)
    )
    rows["time"] = pd.to_datetime(rows.time.astype(float), unit="s", utc=True)
    rows["id"] = rows.time.dt.strftime("%Y%m%dT%H%M%S.%f")
    return rows
```

### The shape of the result

Your files can keep any structure. `load` turns them into what the components take,
usually a data frame with one row per observation:

| Column | When |
| --- | --- |
| `time`, with a UTC timezone | Always for charts, maps and replay |
| `id`, unique and the same on every load | When rows can be selected or linked |
| `lat`, `lon` in degrees | On a map or globe |
| Your measurements, one unit per column | Pass the unit to the component |

A grid or image cube can stay an xarray dataset. Reduce it in the notebook before you
draw it, because components send their rows to the browser.

### HDF5 on a network share

- Find files from their names or folders. Listing a large share is slow.
- Read slices such as `file["power"][a:b]`. `[:]` reads the whole array.
- Files open without a lock, because many NFS servers have no lock service. Do not read
  a file that is still being written. Write it under another name, then rename it.
- For data that never changes, put `functools.lru_cache` on a function that reads one file.

## 3. Use it in the notebook

```python
import constellation_insights as ci
from notebooks.phenomenologies.aurora import data
from notebooks.shared.window import interval

controls = ci.ui.controls()
controls
```

```python
start, end = interval(ci.state(controls))
rows = data.load(start, end)
```

```python
selected = ci.ui.selection("pass", source=rows, key="id")
```

`uv run ci dev aurora` creates the notebook and `uv run ci register aurora` adds it to the
menu. See [Compose a notebook application](composition.md#develop-a-notebook).

Some bundled studies split this in two. `load()` reads the whole week and `within(...)`
cuts it, because a storm or a flare catalog must be read whole to keep its events.

## 4. Draw it on the Overview

Optional. Declare the study and its product in `phenomenologies/aurora.toml`. With
`data.py` as its source, the study does not take part in the weekly publication:

```toml
title = "Aurora"
category = "Atmosphere"
description = "Auroral power along each pass."
icon = "zap"
color = "#61dfb6"
sources = ["data.py"]

[products.power]
title = "Auroral power"
source = "data.py"
geometry = "points"
```

Add `layer` to `data.py`. It gets the product's name and the range of the globe:

```python
def layer(name, start, end):
    rows = load(start, end).rename(columns={"power": "value"})
    rows["label"] = "Campaign pass"
    rows.attrs = {"unit": "GW", "agency": "Example", "description": "Every pass."}
    return rows
```

It needs `time`, `lat`, `lon`, `value` and `label`. `url` is optional. Then list
`{ product = "aurora.power", visible = true }` under `[app.atlas]` in
[constellation-insights.toml](../constellation-insights.toml).

The globe asks again at most every five minutes. If a source cannot be read, its layer is
marked unavailable, the reason is in the server log and the other layers stay. Return only
what is worth drawing, because the page waits for `layer` and carries every row.

The globe still takes satellites, ground sites and the range it shows from the
publication, or from the bundled sample offline.

## Add a constellation

1. Create `constellations/<name>/constellation.toml` with its satellites and instruments.
   See [Add a constellation](../constellations/README.md).
2. Add `<name>` to `constellations` in
   [constellation-insights.toml](../constellation-insights.toml).

Its satellites are then listed under **Bodies**. A track appears after the next CelesTrak
collection and publication. Until then a satellite is listed without one.

## The other way: the collector

`sources/<id>/source.toml` describes a public feed that is collected on a schedule, kept in
the lake and published each week. It suits data that several studies share, that a provider
deletes after a few days, or that needs history. A study that reads its own files does not
need it.
