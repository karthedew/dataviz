# Add a constellation

Create `constellations/<slug>/constellation.toml`. The [GOES-R package](goes-r/constellation.toml) shows shared instruments. [Landsat](landsat/constellation.toml) shows different payloads within one group. [The compiler](../src/dataviz/registry.py) discovers every matching file.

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
description = "In-cloud and cloud-to-ground flashes"

[satellites.60133]
name = "GOES-19"
aliases = ["GOES East"]
summary = "GOES-19 observes weather and lightning over the Americas."
url = "https://www.nesdis.noaa.gov/our-satellites/currently-flying/geostationary-satellites"
instruments = ["GLM"]
```

1. Set the group `name`, `agency` and at least one `[satellites.<NORAD_ID>]` with a display `name`. Members declaring scientific phenomena need at least one instrument. Lower `order` values appear first, defaulting to 1000. Members keep file order. Colors use six-digit hex.
2. Omit `feed` for individual CelesTrak queries by catalog number. For a shared query set `feed = "GROUP=weather"` or another group. Each query is downloaded once. Only listed members are included. A satellite may override `feed` with its own group or `CATNR=<its ID>`.
3. Add `summary` and an HTTPS `url` together. Declare sensors under `[instruments.<code>]`. By default a member uses every declared sensor. An explicit list selects a subset. Instrument aliases support older sensor codes. Satellite aliases match observation platform labels and `?sat=` links. Use exact spelling. IDs, names and aliases must be unambiguous across the fleet.
4. Set `phenomena` to keys from the [phenomenology catalog](../phenomenologies/README.md) to describe observing capabilities. Collecting a new instrument product requires its own observation adapter. Set [related notebooks](#related-notebooks) separately to choose links. Members can override agency, phenomena, links, model settings and instrument selection.
5. Validate offline, then publish a rolling week from the repository root.

```sh
uv run --locked dataviz validate
uv run --locked dataviz refresh
```

An alternate root can be supplied with `--registry PATH`. For metadata edits when all tracks already exist in the saved week, use `dataviz refresh --from-dir data` if the store has no newer publication. A new spacecraft requires a fresh orbit download. The collector fails if any selected member is absent. Published snapshots include the mission metadata, notebook links and model settings used to render them.

## Related notebooks

Set `related_notebooks` before the first table header for a group default, or inside `[satellites.<NORAD_ID>]` for a single spacecraft. A member's list replaces the entire group list. Set `related_notebooks = []` to hide the section. If neither level supplies a list, the panel links to the spacecraft's `phenomena` pages in order.

```toml
related_notebooks = [
    "space_weather",
    { page = "space_weather", title = "Solar flare replay", params = { view = "flares", play = 1 } },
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

For a new type of hardware beyond these shapes, extend the [renderer](../src/dataviz/assets/spacecraft.js) and the model validator. See [the scheduling guide](../README.md#schedule-with-airflow) for updates and [orbit limits](../scripts/orbits/README.md#coordinates-and-limits) for scientific use.

## Ground systems

A fixed constellation uses a `[ground]` table in place of satellite entries. See [weather stations](metar/constellation.toml) and [seismographs](seismographs/constellation.toml). Set the group's name, agency, one or more `phenomena` keys, a ground description and at least one `[instruments.<code>]` table.

- Use `source = "stations"` for a station inventory with unique IDs, names, latitudes and longitudes.
- Use `source = "observations/<key>"` for the primary group of a [station study](../phenomenologies/README.md). Each unique `body` ID, or station label when no ID is supplied, becomes one site. Repeated measurements retain their own times.
- Each source belongs to a single ground group. Use distinct IDs across the fleet. The first phenomenon is the site's primary notebook link.

The observation layer and the inventory are independent. For example, a USGS earthquake epicenter does not identify an individual seismometer. The [body catalog](../src/dataviz/domain.py) exposes fixed and orbiting bodies together through `Atlas().bodies()`.

## State of health and calibration

A prepared batch may include an optional `operations.json` next to `orbits.json`. Its top level contains an HTTPS `source_url` and a nonempty `records` array. Each record has these fields.

| Field | Meaning |
| --- | --- |
| `body` | A satellite NORAD ID as a string or a ground body ID in the same batch |
| `time` | ISO timestamp with an offset, normalized to UTC |
| `metric`, `unit`, `value` | Measurement name, unit and finite numeric reading |
| `instrument` | Omit for body health. Include a sensor code from this body for a calibration readback. |
| `register` | Optional register name on an instrument readback |

The publisher validates identifiers and rejects duplicate timestamps for a body, instrument, metric and register. The overview displays the latest available values. A notebook can inspect the complete history with `atlas.health("60133")` or `atlas.calibration("60133", "GLM")`. Both return `None` when the snapshot has no operational feed. The bundled sample has no operational telemetry. This is a read-only interface with no command transmission.
