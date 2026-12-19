# Satellite State of Health notebooks

Each enabled satellite has an editable notebook here. These notebooks show recorded state-of-health metrics and instrument calibration history independently of the Phenomenologies directory.

Each satellite's `constellations/<group>/constellation.toml` entry sets `soh_notebook` to its repository-relative notebook path, for example `soh_notebook = "notebooks/soh/goes_19.py"`. The Bodies sidebar's **State of Health** link opens `/soh/<NORAD ID>/`, which executes that configured notebook. Renaming the satellite does not change its destination. A missing configured file is reported as an error; bodies without a configured notebook use the generic SOH notebook.

Run the commands below from the repository root. The dashboard routes are served by `uv run constellation-insights serve`; use the host and port printed by that command.

| Satellite | NORAD ID | Notebook | Dashboard route | Edit command |
| --- | --- | --- | --- | --- |
| GOES-19 | 60133 | [goes_19.py](goes_19.py) | `/soh/60133/` | `uv run marimo edit notebooks/soh/goes_19.py` |
| GOES-18 | 51850 | [goes_18.py](goes_18.py) | `/soh/51850/` | `uv run marimo edit notebooks/soh/goes_18.py` |
| NOAA-20 | 43013 | [noaa_20.py](noaa_20.py) | `/soh/43013/` | `uv run marimo edit notebooks/soh/noaa_20.py` |
| NOAA-21 | 54234 | [noaa_21.py](noaa_21.py) | `/soh/54234/` | `uv run marimo edit notebooks/soh/noaa_21.py` |
| Suomi NPP | 37849 | [suomi_npp.py](suomi_npp.py) | `/soh/37849/` | `uv run marimo edit notebooks/soh/suomi_npp.py` |
| Aqua | 27424 | [aqua.py](aqua.py) | `/soh/27424/` | `uv run marimo edit notebooks/soh/aqua.py` |
| Landsat 8 | 39084 | [landsat_8.py](landsat_8.py) | `/soh/39084/` | `uv run marimo edit notebooks/soh/landsat_8.py` |
| Landsat 9 | 49260 | [landsat_9.py](landsat_9.py) | `/soh/49260/` | `uv run marimo edit notebooks/soh/landsat_9.py` |
| GPM Core | 39574 | [gpm_core.py](gpm_core.py) | `/soh/39574/` | `uv run marimo edit notebooks/soh/gpm_core.py` |
| SDO | 36395 | [sdo.py](sdo.py) | `/soh/36395/` | `uv run marimo edit notebooks/soh/sdo.py` |

## Data and time selection

All notebooks use the shared `watch_snapshots(ranges=True)` reader and `plots.soh(atlas, body_id, data=soh_data)` renderer. The body ID is fixed in its own cell. The reader keeps the notebook on one immutable publication, supports selected UTC ranges, and refreshes when a new publication becomes available. A historical selection remains tied to its selected data.

The served dashboard can override the separate `soh_data` cell with operational history already loaded for that same snapshot. In the editor its default `None` asks the renderer to read the selected atlas. This lets served pages share their history without copying readings into notebook source.

Some publications contain no operational readings for a satellite or instrument. The dashboard explicitly shows that absence; it does not invent telemetry or infer a healthy status. Instrument metadata can still be shown when no calibration readings are available.

## Customization

Add satellite-specific analysis cells after the shared atlas cell. Read body-level history with `atlas.health(body_id)` and instrument history with `atlas.calibration(body_id, instrument_code)`. Keep timestamps and units attached to readings, and retain the selected `atlas` so added panels agree with the dashboard's publication and time range.

The generic [SOH notebook](../soh.py) remains available for other bodies. These satellite notebooks are not registered as phenomenology notebooks.
