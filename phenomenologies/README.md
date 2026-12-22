# Add a phenomenology to Constellation Insights

## Composed Marimo application

Run `uv run ci dev aurora` to create or reopen `notebooks/phenomenologies/aurora/notebook.py`
with an Observations view in `views/observations/`. Use `uv run ci dev aurora --preview`
to see the draft in the application. Register it with `uv run ci register aurora`, run
`uv run ci check`, and submit the notebook and [app declaration](../constellation-insights.toml)
together for review. See [Compose a notebook application](../docs/composition.md#develop-a-notebook).

Only the root `[[app.pages]]` entries populate the `ci app` menu. This folder keeps
declarations only. The notebooks live under [`notebooks/phenomenologies/`](../notebooks/phenomenologies/).
Add a nested `phenomenology.toml` only if you want the [science page preview](../docs/composition.md#optional-science-page-preview)
used by the Fire and Lightning examples. For a notebook using its own measurements,
start with [the Python UI](../docs/composition.md#build-a-page-in-python).

### Products on the Overview

A study names its geographic outputs under `[products.<name>]` in `<key>.toml`. The
application refers to them as `<key>.<name>`, such as `lightning.storm_cells`.

```toml
[products.storm_cells]
title = "Storm cells"
source = "derived/storm_detection@1.0.0"  # a group in sources, or derived/<id>@<version>
geometry = "outlines"                     # points, outlines or none
symbol = "ring"                           # optional, default the study's symbol
complete = false                          # optional; true means an empty window is zero
```

`[app.atlas].layers` in the [app declaration](../constellation-insights.toml) chooses
which products the `ci app` Overview draws and which start visible. A product with
`geometry = "none"`, such as `space_weather.xray_flux`, has no Earth position, so the
Overview cannot draw it. An unlisted product stays with its study. Earthquake epicenters
and volcano notices set `complete = true`, because their feeds list every event. A
window without coverage of another product says so, instead of showing zero.
Listing a product never runs a model, and it does not change the menu or collection.
`constellation-insights validate` reports a source that is not in `sources`, an unknown
algorithm or version, and outlines that do not come from a storms result. `ci app --check`
reports the same for an app with `[app.atlas]`, and also unknown, repeated and
non-geographic layers.

## Weekly application

A file named `<key>.toml` in this directory registers a notebook. Keys start with a lowercase letter and use lowercase letters, digits or underscores. The key is also the URL path. Choose a unique key such as `station_temperature`. The shared [marimo notebook](../notebooks/phenomenology.py) supplies Observations, Presentation and Bulletin. Create `notebooks/<key>.py` to replace it with a custom calculation, event player or plot.

### Example

To try a second temperature notebook on a development copy of the bundled observations, copy `data/samples/weather.json` to `data/samples/station_temperature.json` and add `phenomenologies/station_temperature.toml`.

```toml
title = "Station temperature"
description = "Compare temperatures reported by airport stations."
category = "Atmosphere"
order = 15
icon = "cloud-sun"
color = "#59c8ff"
mode = "stations"
center = [32, -95]
overview = "off"
sources = ["observations/station_temperature", "stations"]
instruments = ["TEMP"]
```

Validate the files offline. For a development store that uses the bundled week, publish with `uv run --locked constellation-insights ingest`, then restart the dashboard server to discover the new route. The example shares the existing weather sites. Declare a new [ground constellation](../constellations/README.md#ground-systems) only for a new set of bodies.

```sh
uv run --locked constellation-insights validate
uv run --locked constellation-insights refresh --from-dir data --dry-run
uv run --locked constellation-insights ingest
uv run --locked marimo edit notebooks/phenomenology.py -- --study=station_temperature
```

- `overview = "on"` draws the layer initially. `"off"` lets the viewer enable it. `"skip"` omits it from the main globe while retaining the notebook and its data. The [volcanology](volcanology.toml) layer, when enabled, places USGS notices at summit coordinates by publication time. A notice can be a routine update.
- `mode` accepts `events`, `stations` or `series`. Use `body = "earth"` or `"sun"`. Geographic layers support `dot`, `bolt`, `diamond` and `ring` symbols. Centers use latitude then longitude. Icons come from the [bundled collection](../src/constellation_insights/assets/vendor/icons.json).
- `sources` lists Zarr groups. The first group for a standard study is `observations/<key>`. Additional observation groups can be shared between notebooks without their own route. `atlas.sources(key)` reads all available groups from one snapshot on their native axes. The generic plot uses the first group. Use a custom notebook for joins across different times, coordinates or units.
- `instruments` lists the relevant sensor codes. An instrument or platform declared here describes a capability. Attribution of a particular measurement depends on the source records.

## Supplemental feeds

These feeds are declared after the first source of their notebook. The generic plot does not draw them. They appear as [derived products](../algorithms/README.md) where one is declared, and in `atlas.sources(key)`. A batch without one of them still publishes, and products that need it are left out. The bundled `data/` folder has none.

| Notebook | Feed | Value |
| --- | --- | --- |
| Space weather | `solar_wind`, `solar_wind_density`, `imf_bz` | Speed, density and GSM Bz at the L1 craft in use at the time |
| Space weather | `protons`, `electrons` | Flux of protons from 10 MeV and electrons from 2 MeV at each GOES |
| Space weather | `geomagnetic_field` | Northward field Hp at each GOES, without minutes of thruster firing |
| Lightning | `lightning_rate` | Flashes per observed minute, for each hour and GOES |
| Fire | `thermal_power` | Power of all detections, for each hour and satellite |
| Fire | `landsat_scenes` | Cloud cover of each catalogued Landsat scene |
| Weather | `wind_speed`, `dewpoint`, `pressure` | Further readings from the same airport reports |

Several of them hold two satellites. Select one `platform` before you take a minimum, a maximum or a mean.

## Observation feeds and events

The first source of a notebook needs `samples/<name>.json` in the published batch. Further `observations/<name>` sources are read when their file is there. See [weather](../data/samples/weather.json) for a complete file. Include `title`, `agency`, `source_url`, `description`, `variable`, `unit` and nonempty `records`. Each record carries an offset-aware ISO time, a finite numeric `value`, a `label`, `lat` and `lon`. Set both coordinates to null for a nongeographic series. Include `body` and `instrument` where known. A matching `platform` name or alias can also identify a satellite in the published registry.

For a new provider, stage these files alongside the rest of a complete weekly batch and use `constellation-insights refresh --from-dir PATH`. For live data, declare the provider under [sources](../sources/) and add the feed to `FEEDS` in [weekly.py](../src/constellation_insights/publishing/weekly.py), which writes that same file from the lake. A TOML entry here cannot fetch data by itself.

Tag a group of individual measurements with a common `event` string, then define the event on the study. For instance, a detector could assign all observations within a cold spell the same ID.

```toml
[[events]]
name = "Cold spells"
group = "observations/station_temperature"
tag = "event"
```

The event group must be listed in `sources`. A tag names a one-dimensional coordinate or variable in that group. The [Lightning notebook](../notebooks/lightning.py) uses a dedicated `storms` group with a `storm` coordinate for detailed flash replay.

```python
from constellation_insights.storage.store import Atlas

atlas = Atlas()
flashes = atlas.event("lightning", "Thunderstorms", "cochabamba")
weather = atlas.sources("weather")["observations/weather"]
catalog = atlas.bodies()
relevant_bodies = atlas.bodies("volcanology")
```

For a new automated event detector, see [derived products](../algorithms/README.md). Preserve source records and the detector version so another scientist can reproduce the selection.
