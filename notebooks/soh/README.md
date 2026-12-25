# Satellite State of Health notebooks

Each enabled satellite has a notebook here at `notebooks/soh/<name>/notebook.py`. It contributes only a grid of
charts named `health_view`. The application draws the header above it with the satellite's name, constellation,
agency, NORAD ID and instruments, so the notebook names no satellite and no NORAD ID in its cells.

Each satellite's `constellations/<group>/constellation.toml` entry sets `soh_notebook` to its notebook, for example
`soh_notebook = "notebooks/soh/goes_19/notebook.py"`. `uv run ci app` serves it at `/soh/<NORAD ID>/`. The **State of
Health** link in Bodies opens that page with the same UTC range. Several satellites can share one file. Renaming a
satellite does not change its page. A missing file is a configuration error.

| Satellite | NORAD ID | Notebook | Page in `ci app` |
| --- | --- | --- | --- |
| GOES-19 | 60133 | [goes_19](goes_19/notebook.py) | `/soh/60133/` |
| GOES-18 | 51850 | [goes_18](goes_18/notebook.py) | `/soh/51850/` |
| NOAA-20 | 43013 | [noaa_20](noaa_20/notebook.py) | `/soh/43013/` |
| NOAA-21 | 54234 | [noaa_21](noaa_21/notebook.py) | `/soh/54234/` |
| Suomi NPP | 37849 | [suomi_npp](suomi_npp/notebook.py) | `/soh/37849/` |
| Aqua | 27424 | [aqua](aqua/notebook.py) | `/soh/27424/` |
| Landsat 8 | 39084 | [landsat_8](landsat_8/notebook.py) | `/soh/39084/` |
| Landsat 9 | 49260 | [landsat_9](landsat_9/notebook.py) | `/soh/49260/` |
| GPM Core | 39574 | [gpm_core](gpm_core/notebook.py) | `/soh/39574/` |
| SDO | 36395 | [sdo](sdo/notebook.py) | `/soh/36395/` |

GOES-19 and GOES-18 have their own grids. The other eight show the modelled track and the latest readings.

## Edit a notebook

Run this from the repository root.

```sh
uv run ci dev notebooks/soh/goes_19/notebook.py
```

The file belongs to exactly one satellite, so `ci dev` opens it for GOES-19 with local time controls. If several
satellites share a file, add `--satellite <NORAD ID>`. Add `--preview` to see the page in the application at
`/soh/60133/` instead. Click **Run** if your Marimo settings do not run a notebook when it opens.

A notebook reads its satellite and range in two cells. The editor shows the controls of
the first one. The application draws them in its toolbar instead.

```python
import constellation_insights as ci
from notebooks.shared import health
from notebooks.shared.window import interval
from notebooks.soh import data

controls = ci.ui.controls()
controls
```

```python
satellite = ci.satellite()  # name, constellation, agency and instruments
period = interval(ci.state(controls))
track = data.track(data.ROOT, satellite.id, *period)
readings = data.readings(data.ROOT, satellite.id, *period)
```

`ci.satellite()` raises `LookupError` in a notebook that no satellite uses. `ci.state()` also holds the NORAD ID as
`satellite`. The host sets it. A `satellite` in the address has no effect.

## Data

[`data.py`](data.py) is the only file here that reads measurements. Offline it reads the project's files, otherwise the
selected publication. [`notebooks/shared/health.py`](../shared/health.py) draws what a notebook has loaded.

- `track` gives positions modelled from orbital elements with SGP4 in `data/orbits.json`. The charts label them as
  modelled. They are not telemetry. Suomi NPP has no track in the bundled sample.
- `readings` gives recorded housekeeping and calibration readings from `data/operations.json`. The bundled sample has
  no such file, so every telemetry chart says `No reading in this time range` offline. Only the modelled track is
  real data there.
- `chart(..., tolerance="1h")` shows the nearest reading within one hour of the cursor and breaks the line where
  readings are more than two hours apart.

The notebooks never invent telemetry or a health verdict.

## The generic notebook

[`generic/notebook.py`](generic/notebook.py) shows the recorded history of any body, including airports and other
ground stations. The application does not serve it. It reads the publication with `watch_snapshots(ranges=True)` and draws
`plots.soh(atlas, body_id, data=soh_data)`. To open it for one body in the editor, run this.

```sh
uv run marimo edit notebooks/soh/generic/notebook.py -- --body 60133
```

Neither kind of notebook is a phenomenology. None needs an `[[app.pages]]` entry.
