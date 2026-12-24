# Add a constellation

Create `constellations/<slug>/constellation.toml`. The [GOES-R package](goes-r/constellation.toml) shows shared instruments. [Landsat](landsat/constellation.toml) shows different payloads within one group. [The compiler](../src/constellation_insights/config/registry.py) discovers every matching file.

Here is a shortened example using an existing spacecraft. Use a unique NORAD ID for a new entry. A second declaration of 60133 is rejected.

```toml
name = "GOES-R"
agency = "NOAA"
order = 10
color = "#54deff"
feed = "GROUP=weather"
phenomena = ["lightning", "space_weather"]

[model]
deck = "boom"
panels = 5

[instruments.GLM]
name = "Geostationary Lightning Mapper"
slug = "glm"
description = "In-cloud and cloud-to-ground flashes"
url = "https://www.goes-r.gov/downloads/resources/documents/GOES-RSeriesDataBook.pdf"

[satellites.60133]
name = "GOES-19"
soh_notebook = "notebooks/soh/goes_19/notebook.py"
aliases = ["GOES East"]
summary = "GOES-19 observes weather and lightning over the Americas."
url = "https://www.nesdis.noaa.gov/our-satellites/currently-flying/geostationary-satellites"
instruments = ["GLM"]
```

1. Set the group `name`, `agency` and at least one `[satellites.<NORAD_ID>]` with a display `name`. Members declaring scientific phenomena need at least one instrument. Lower `order` values appear first, defaulting to 1000. Members keep file order. Colors use six-digit hex.
2. Omit `feed` for individual CelesTrak queries by catalog number. For a shared query set `feed = "GROUP=weather"` or another group. Each query is downloaded once. Only listed members are included. A satellite may override `feed` with its own group or `CATNR=<its ID>`.
3. Add `summary` and an HTTPS `url` together. Declare sensors under `[instruments.<code>]`, giving each a `name` and `slug`. `description` and an external HTTPS `url` are optional. Slugs use lowercase letters and digits separated by single hyphens, start with a letter, and must be unique within the constellation. Keep the code stable: observations, health readings and calibration join on that code. By default a member uses every declared sensor. An explicit list selects a subset. Instrument aliases support older sensor codes. Satellite aliases match observation platform labels and `?sat=` links. Use exact spelling. IDs, names and aliases must be unambiguous across the fleet.
4. Set `phenomena` to keys from the [phenomenology catalog](../phenomenologies/README.md) to describe observing capabilities. Collecting a new instrument product requires its own observation adapter. Set [related phenomenologies](#related-phenomenologies) separately to choose links. Members can override agency, phenomena, links, model settings and instrument selection.
5. Set `enabled = false` at the top of a file to switch a group off. Its satellites are not collected, listed or drawn. The file is still checked. Set it back to `true`, or remove the line, to restore the group.
6. Add the NORAD ID of a new satellite to the `each` list in [sources/celestrak_gp/source.toml](../sources/celestrak_gp/source.toml). The pipeline asks CelesTrak by number and only for those listed there, whatever `feed` says. Take the ID out again when you remove the satellite. Himawari-9, Meteosat-12 and both Sentinel-3 are listed already, so `enabled` is all their groups need.
7. Validate offline, then collect the orbits and publish from the repository root. `validate` names an ID that is missing or no longer declared. A running pipeline reads the change by itself and asks for the new orbits at its next check, within six hours.

```sh
uv run --locked constellation-insights validate
uv run --locked constellation-insights pipeline run --once --source celestrak_gp
```

An alternate root can be supplied with `--registry PATH`. For metadata edits when all tracks already exist in the saved week, use `constellation-insights refresh --from-dir data` if the store has no newer publication. A new spacecraft requires a fresh orbit download. Until then it is left out of the published week. Published snapshots include the mission metadata, notebook links and model settings used to render them.

Older declarations and snapshots without an instrument slug remain readable: the code supplies a lowercase, hyphenated slug. New declarations should spell out the slug so future display-name edits do not change it. Missing descriptions and URLs render without empty labels. External instrument URLs must use HTTPS and cannot contain credentials, whitespace or backslashes.

## Show a package in `ci app`

The [app declaration](../constellation-insights.toml) lists the packages that `ci app` shows, by folder name. Their order is the group order in Bodies.

```toml
[app]
title = "Constellation Insights"
shell = "atlas"
overview = "constellation_data.overview"
constellations = ["goes-r", "jpss", "eos", "landsat", "gpm", "sdo"]
```

Without `constellations`, `ci app` has no satellite pages and Bodies behaves as on the weekly server. The list may name a package with `enabled = false`, because `enabled` only decides what is collected. `ci app --check` names an unknown folder and suggests the nearest one. A package without `[satellites.<NORAD id>]`, such as `metar`, is rejected. Ground stations come from the published inventory.

## Platforms without an Earth orbit

Craft near the Sun-Earth L1 point and ground networks have no NORAD ID. Declare them as `[platforms.<id>]`, with lowercase letters, digits and `-` in the ID. See [L1](l1/constellation.toml) and [Ground networks](ground/constellation.toml).

```toml
[platforms.solar-1]
name = "SOLAR-1"
aliases = ["SOLAR1"]
location = "l1"
```

`location` is required and is `l1` or `ground`. `feed` and `model` are not accepted, because nothing is asked of CelesTrak and nothing is drawn on the globe. `name`, `aliases`, `agency`, `summary`, `url` and `instruments` work as they do for satellites. These entries are read by [declare.py](../src/constellation_insights/config/declare.py). The dashboards served today ignore them.

## Related Phenomenologies

The Bodies sidebar labels these links **Related Phenomenologies**. The declaration key remains `related_notebooks` for compatibility. Set it before the first table header for a group default, or inside `[satellites.<NORAD_ID>]` for a single spacecraft. A member's list replaces the entire group list. Set `related_notebooks = []` to hide the section. If neither level supplies a list, the panel links to the spacecraft's `phenomena` pages in order. State of health has its own dashboard link, separate from these science notebooks.

```toml
related_notebooks = [
    "space_weather",
    { page = "space_weather", title = "Solar flare replay", params = { view = "observations", play = 1 } },
    { title = "Earthquake story", url = "https://marimo-team.github.io/marimo-studio/examples/earthquakes?view=story" },
]
```

A page key uses the registered notebook title. An inline table can customize the title and pass string or integer query parameters. External notebooks require a title and an HTTPS URL without credentials. Validation rejects unknown pages and duplicate destinations. See [SDO](sdo/constellation.toml) for a replay link and [JPSS](jpss/constellation.toml) for a NOAA-20 override. Run the validation and refresh commands above to publish changes.

## Illustrative 3D model

Use `[model]` for shared settings and `[satellites.60133.model]` for overrides. The renderer uses relative sizes. The spacecraft's orbit height is calculated independently from orbital elements.

| Key | Accepted values |
| --- | --- |
| `deck` | `imager` (default), `boom`, `radar` |
| `wings`, `panels` | 1–2 wings, 1–12 panels per wing |
| `width`, `height`, `depth` | 1–6 |
| `panel_height` | 0.5–5 |
| `primary_radius`, `secondary_radius`, `dish_radius` | 0.1–2 for the imager deck |
| `dark_body`, `side_sensor` | Boolean flags for the body and optional imager side sensor |

For a new type of hardware beyond these shapes, extend the [renderer](../src/constellation_insights/assets/spacecraft.js) and the model validator. See [the scheduling guide](../README.md#schedule-with-airflow) for updates and [orbit limits](../scripts/orbits/README.md#coordinates-and-limits) for scientific use.

## Ground systems

A fixed constellation uses a `[ground]` table in place of satellite entries. See [weather stations](metar/constellation.toml) and [seismographs](seismographs/constellation.toml). Set the group's name, agency, one or more `phenomena` keys, a ground description and at least one `[instruments.<code>]` table with a name and slug. Add an optional HTTPS `url` under `[ground]` for more information about the system. Ground instruments accept the same optional description, URL and aliases as satellite instruments.

- Use `source = "stations"` for a station inventory with unique IDs, names, latitudes and longitudes.
- Use `source = "observations/<key>"` for the primary group of a [station study](../phenomenologies/README.md). Each unique `body` ID, or station label when no ID is supplied, becomes one site. Repeated measurements retain their own times.
- Each source belongs to a single ground group. Use distinct IDs across the fleet. The first phenomenon is the site's primary notebook link.

The observation layer and the inventory are independent. For example, a USGS earthquake epicenter does not identify an individual seismometer. The [body catalog](../src/constellation_data/domain.py) exposes fixed and orbiting bodies together through `Atlas().bodies()`.

## State of health and calibration

State of health says how a body works, such as its temperatures, currents, modes and orbit, and how late its data arrives. Calibration says how an instrument is tuned, as read back from its registers and coefficients.

Each satellite can explicitly select its State of Health notebook with `soh_notebook` inside its `[satellites.<NORAD_ID>]` table:

```toml
[satellites.60133]
name = "GOES-19"
soh_notebook = "notebooks/soh/goes_19/notebook.py"
```

This optional field has the form `notebooks/soh/<name>/notebook.py`. The folder name uses lowercase letters, digits and underscores and starts with a letter. The loader rejects other forms, including the old flat `notebooks/soh/<name>.py`, a missing file and a link that leaves the project. Set the field on each satellite; it is not a shared group default. Several satellites can name the same file. No path is inferred from a satellite's name or NORAD ID. All ten enabled satellites declare one. These notebooks are separate from `related_notebooks` and the phenomenology catalog. `ci app` serves each at `/soh/<NORAD_ID>/` below a common header. There, Bodies links to it only when the field is set. The weekly server's `/soh/<NORAD_ID>/` always runs the generic notebook. See [State of Health notebooks](../notebooks/soh/README.md).

A prepared batch may include an optional `operations.json` next to `orbits.json`. Its top level contains an HTTPS `source_url` and a nonempty `records` array. Each record has these fields.

| Field | Meaning |
| --- | --- |
| `body` | A satellite NORAD ID as a string or a ground body ID in the same batch |
| `time` | ISO timestamp with an offset, normalized to UTC |
| `metric` | Measurement name. Put the period in the name of a statistic, such as `Delivery delay, median 24 h` |
| `value`, `unit` | Finite numeric reading and its unit. Use `1` for a plain number |
| `text` | A word instead of `value` and `unit`, such as `No eclipse` |
| `instrument` | Omit for the body itself. Include a sensor code from this body for a reading of that instrument |
| `register` | The register or field that holds a calibration readback. Omit it for the health of an instrument |

The publisher validates identifiers and rejects duplicate timestamps for a body, instrument, metric and register. The Bodies sidebar opens the selected body's independent State of health dashboard. Readings with a `register` appear as Calibration and the others as State of health. A notebook can inspect the history with `atlas.health("60133")` or `atlas.calibration("60133", "GLM")`. The second returns every reading of that instrument, both with and without a register. Both return `None` when the snapshot has no operational feed. The bundled sample has none. This is a read-only interface with no command transmission.

### Where the readings come from

[weekly_health.py](../src/constellation_data/publishing/weekly_health.py) writes the file from the collected sources. Satellite telemetry is not public, so it uses what agencies do publish.

| Readings | Origin | Source |
| --- | --- | --- |
| GOES temperatures, solar array currents, eclipse, yaw flip and operating modes | Measured on board. One value an hour, every three hours for SUVI | [noaa_goes_housekeeping](../sources/noaa_goes_housekeeping/source.toml) |
| ABI, EXIS and SUVI registers | Values written in the same files. Planck, kappa and GSICS coefficients are set on the ground | [noaa_goes_housekeeping](../sources/noaa_goes_housekeeping/source.toml) |
| Thruster firing, last 24 h | Minutes counted from the flag in the GOES magnetometer feed | [noaa_swpc](../sources/noaa_swpc/source.toml) |
| Delivery delay and time since the newest file | Worked out from public file listings | [noaa_delivery](../sources/noaa_delivery/source.toml) |
| Catalog delay of Landsat, processing delay of Aqua and GPM, and time since the newest file | Worked out from catalog entries. NASA's ends when its archive last changed the record, and the catalog can list the file an hour later | [usgs_landsat](../sources/usgs_landsat/source.toml), [nasa_cmr](../sources/nasa_cmr/source.toml) |
| Perigee and apogee height | Worked out from orbital elements | [celestrak_gp](../sources/celestrak_gp/source.toml) |
| NOAA status | Words from NOAA's status page, at the date printed there. The page can be weeks old | [noaa_ospo](../sources/noaa_ospo/source.toml) |
| Time since the last airport report | Worked out from the reports | [iem_metar](../sources/iem_metar/source.toml) |

Solar array currents are raw counts. The files give no scale for them, so they cannot be read as amperes. Only GOES-18 and GOES-19 have readings from on board. Seismographs have no operational reading. The median of 24 h appears once a whole day has been collected. A thruster firing is counted over the hours of the last day that were collected.
