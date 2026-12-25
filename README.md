# Constellation Insights

Constellation Insights combines independent Marimo notebooks in one application.
The [app declaration](constellation-insights.toml) selects the shell, the notebook
menu and shared controls. See the [directory layout](IMPLEMENTATION_PLAN.md#target-shape)
for where to put a notebook or a reusable part of the UI. The
[package layout and audit](docs/package-layout.md) records the implementation
responsibilities, import rules and remaining gaps.

The [interactive architecture guide](docs/architecture.html) and its
[PlantUML source](docs/architecture.puml) cover the proposed science platform,
from satellite measurements through competing storm models to a shared notebook replay.
Open the HTML file in a browser to use it offline.

## Create a notebook

From a feature branch, run `uv run ci dev aurora`. This creates a starter at
`notebooks/phenomenologies/aurora/notebook.py` with an Observations view if needed and opens
it in the local Marimo editor with the CI components and shared controls. Use
`uv run ci dev lightning` to edit an existing example.

When you're ready, run `uv run ci register aurora` and `uv run ci check`. Submit the notebook
and [menu change](constellation-insights.toml) together for maintainer review. Checks
run locally for now. Automated checks will follow the move to GitLab.
The [author guide](docs/composition.md#develop-a-notebook) also covers previewing a draft in the full app.

## Run the composed Marimo application

Run `uv run ci app` and open [the globe](http://127.0.0.1:8766/). Use **Bodies** to
explore satellites and ground stations. Click a satellite to see its mission and instruments,
and follow **State of Health** to its health grid. The toolbar calendar sets the UTC interval
for the globe and notebooks. Choose a preset or enter exact start and end times, then click
**Apply time range**. Open **Phenomenologies** for Weather, Lightning, Fire, Earthquakes,
Space Weather or Volcanology. Each notebook fills the area below the toolbar.
Weather, Earthquakes and Volcanology also offer **Briefing** and **Bulletin** views;
Earthquakes includes **Story**, and Lightning includes **Models**.
Click the application title to return to the globe with
its camera, layers and replay cursor as you left them.

The [app declaration](constellation-insights.toml) selects the globe shell and defines
the notebook menu and shared choices. See [Compose a notebook application](docs/composition.md)
to add a page or preview a draft. The examples use bundled data. The
[UI components](docs/composition.md#build-a-page-in-python) also work with your own tables.
The [performance guide](docs/performance.md) records measured loading costs and how to
repeat the benchmarks.

## What is in the application

| Level | What you can do |
| --- | --- |
| Constellation view | Replay a week of observations beside estimated satellite tracks on a globe or a 2D map. **Bodies** lists satellites and ground stations. **Settings → Layers** chooses the observations. The eye icon hides the floating controls. |
| [Phenomenologies](phenomenologies/README.md) | Explore one subject in **Observations**. Some studies add **Briefing** and **Bulletin** views. |
| [State of Health](notebooks/soh/README.md) | Open a satellite from **Bodies** and follow **State of Health** to its own notebook. |
| [Analysis](docs/analysis.md) | Compare sources, query the full archive and try your own models in Python. |

The [constellation registry](constellations/README.md) describes bodies and their instruments. The bundled sample has no engineering readings, so State of Health shows empty states offline. [Live data](#run-with-live-data) includes them.

| Task | Command |
| --- | --- |
| Serve the application with the bundled week | `CONSTELLATION_INSIGHTS_STORAGE=local uv run --locked ci app` |
| Serve it with data collected on this computer | `CONSTELLATION_INSIGHTS_STORAGE=collected uv run --locked ci app` |
| Edit a study | `uv run ci dev weather` |
| Edit a satellite’s State of Health notebook | `uv run ci dev notebooks/soh/goes_19/notebook.py` |
| Change the aggregation or model in Python | `uv run --locked marimo edit notebooks/analysis.py -- --study=space_weather` |
| Compose a replay in marimo | `uv run marimo edit notebooks/layers.py` |
| Check constellation, storage and algorithm definitions | `uv run --locked constellation-insights validate` |
| Publish updated algorithms on the stored observations | `uv run --locked constellation-insights derive` |
| Collect all sources and publish every hour | `uv run --locked constellation-insights pipeline run` |
| Publish one week of the collected data, without network | `uv run --locked constellation-insights publish` |
| Write the globe and its data to one HTML file | `uv run constellation-insights export --output .local/constellation-insights.html` |
| Download and build all twelve NASA Blue Marble months | `uv run scripts/imagery/blue_marble.py --all --download` |
| Run the Python and JavaScript tests | `uv run pytest -q`, `node --test --test-isolation=none tests/*.test.cjs` |
| Check the notebooks and source | `uv run ci check`, `uv run ruff check`, `uv run ruff format --check` |

Use Python 3.14 and [uv](https://docs.astral.sh/uv/). The included imagery, plots and observations work offline. Both Earth views load finer [Sentinel-2 imagery](src/constellation_insights/assets/tiles.md) from EOX at levels 5–14. With WebGL 2, **3D Globe** also loads [Mapzen elevation tiles](https://registry.opendata.aws/terrain-tiles/) from AWS. Neither service requires an API key.

## Places and offline imagery

Open **Places** beside **3D Globe** and **2D Map**, or use the pin in the
storm and volcano map controls. Search for `Denver, CO`, `São Paulo` or
`39.73915, -104.9847`. Use the arrow keys and Enter to pick a match.
The pin follows you between projections. **Show city names** hides or shows
other cities. Searching moves the camera and leaves the observation selection,
storm region and replay time intact.

The [bundled GeoNames index](scripts/geography/README.md) covers 34,297 cities
and capitals in 244 countries and territories. It works without an API key
or internet access, including in exported HTML. It does not index addresses or
businesses. Search text stays in the browser. With the default online imagery,
tile requests can reveal the area in view.

Use the same places in Python. A city name or a `Place` works as the `center`
of `plots.earth`, `plots.tiles` and `plots.replay`. Filter measurements explicitly
when an analysis needs a distance cutoff.

```python
import constellation_insights as ci
from constellation_data import plots

denver = ci.places.search("Denver, Colorado")
plots.earth(center=denver)

# With an xarray observation dataset in the notebook
nearby = ci.places.within(observations, denver, radius_km=100)
```

For **global offline imagery**, run the [Blue Marble builder](scripts/imagery/NASA.md)
from the checkout while connected. It downloads 5.14 GB from NASA, checks
the source images and builds 3.66 GB of local tiles. Rerun the same command
to resume after an interruption. The archives stay outside Git.

```sh
uv run scripts/imagery/blue_marble.py --all --download
```

Start the app with the archive directory. This enables the monthly imagery
and keeps online detail available when connected.

```sh
CONSTELLATION_INSIGHTS_BLUE_MARBLE="$PWD/.local/blue-marble" \
  uv run --locked ci app
```

The map and globe select a 2004 composite by the replay's UTC month.
Use it for seasonal context. The scientific layers carry the actual
observations. Partial installations use the nearest month. The monthly
archives cover zoom levels 0–8, with the bundled texture at the poles.

For **local aerial detail**, [prepare a regional raster
archive](src/constellation_insights/assets/tiles.md#offline-regional-imagery).
For example, after [preparing the Denver sample](scripts/imagery/README.md),
start the app with the dependencies already installed.

```sh
CONSTELLATION_INSIGHTS_STORAGE=local \
CONSTELLATION_INSIGHTS_MBTILES="$PWD/.local/denver.mbtiles" \
  uv run --offline --locked ci app
```

Open [the app](http://127.0.0.1:8766/) and choose **Places → View offline
imagery**. Set both archive variables to layer the regional photos over
monthly Blue Marble. Embedded notebooks and standalone HTML retain place
search and the bundled global base. The archives stay on the server.

For **global imagery with local detail**, add
`CONSTELLATION_INSIGHTS_IMAGERY=hybrid` to the server environment alongside
either or both archives. Connected browsers request Sentinel-2 tiles from EOX
at zoom 9–14 with the monthly archives, or 5–14 without them. The globe also
requests terrain from AWS. Set `CONSTELLATION_INSIGHTS_IMAGERY=offline` to
disable both providers. Restart the server and reload open tabs after
changing modes.

## Run with live data

For the existing Docker and Kind deployment, follow the [local stack rollout](docs/stack.md) and [Huron catalog guide](docs/catalog.md). The main Dataviz endpoint serves the globe, six science notebooks and State of Health on port 8766. One verified route selects the Polaris namespace in both Dataviz and Airflow.

Open the calendar button to see the current cutoff and snapshot. In `ci app`, choose a rolling preset to follow new publications. An idle overview reloads when a publication changes. An open notebook offers **Load new data** so you can finish the current analysis. **Delayed** indicates that the latest cutoff is at least two hours old. Airflow checks for due sources every five minutes and publishes hourly at :08 UTC. Individual feeds may end earlier.

For **Historic**, choose the first and last calendar days or enter exact UTC times, then **Apply time range**. The interval includes the start and excludes the end. Presets anchor to the latest publication. A range of up to 30 days follows you between the overview, science notebooks and Analysis. Open **Replay** to scrub the selected interval on the globe or 2D map. Overlapping published weeks contribute each time interval once. A partial-coverage notice identifies gaps; the offline sample covers just one week. Historical Kp charts show completed measurements within the range. For historical forecasts, open a published seven-day replay. Daily maintenance retains midnight UTC snapshots for 365 days. **Analysis → Full archive** supports raw queries of up to seven days and 200 MB per load.

**Lakehouse:** [Install the Airflow DAGs and connect the notebooks](docs/airflow.md) to the Polaris Icechunk repositories on RustFS. Scheduled jobs poll, repair late data, publish the weekly view and maintain the archive. You can also trigger a historical backfill or seed a week. To open the read-only dashboard from the host with the sibling kind deployment:

```sh
POLARIS_URL=http://localhost:8181 S3_ENDPOINT=http://localhost:9100 \
  uv run --locked --env-file "${LAKEHOUSE_ROOT:-$HOME/repo/lakehouse}/k8s/.env.reader" ci app --port 8766
```

In **Analysis → Icechunk read performance**, compare serial and parallel xarray loads on the same snapshot. **Full archive** reports the elapsed time for your actual selection. `CONSTELLATION_INSIGHTS_READ_WORKERS` defaults to four; set it to one for serial reads.

**Local filesystem:** With no lakehouse settings, use the following commands for a standalone installation:

```sh
uv run --locked constellation-insights pipeline seed    # once, or after days without collecting
uv run --locked constellation-insights pipeline run     # keeps running, stop with Ctrl-C
CONSTELLATION_INSIGHTS_STORAGE=collected uv run --locked ci app   # in a second terminal
```

`pipeline run` collects the [declared sources](sources/) on their own schedules into the lake at `.local/lake`. Once an hour it publishes the seven days that end at the last whole UTC hour to `.local/atlas`, and the pages follow. Publishing only reads the lake. If a publication fails, the last one stays in place. All sources are public and need no account, and all satellites are American. Their limits add up to about 1.6 GB of downloads a day.

| Task | Command |
| --- | --- |
| Collect what is due once and publish, for cron | `uv run --locked constellation-insights pipeline run --once` |
| Collect without publishing | `uv run --locked constellation-insights pipeline run --no-publish` |
| See the last attempt of every source | `uv run --locked constellation-insights pipeline status` |
| See the most each source may download in a day | `uv run --locked constellation-insights pipeline plan` |
| Preview retention without changing the archive | `uv run --locked constellation-insights pipeline gc --dry-run` |
| Check a week without publishing it | `uv run --locked constellation-insights publish --dry-run` |
| Publish a past week | `uv run --locked constellation-insights publish --end 2026-12-17T14:00` |

**Seeding.** Most feeds only offer their newest hours or days, so the lake cannot hold a full week at first. `pipeline seed` takes thinned samples of the past week for weather, lightning, fire and X-ray flux, by the same rules as the pages. They are used only for hours that were not collected, and no reading counts twice. Seed before the first publication, because lightning can otherwise be missing and the week is then refused. The other feeds start with the pipeline. The description of each feed says when its readings begin.

**Past weeks.** `publish --end` puts a week that ended earlier on its own branch, such as `week-2026-12-17T14Z`, and prints its snapshot ID. Open it with `Atlas(snapshot="<id>")` or `CONSTELLATION_INSIGHTS_STORAGE=collected CONSTELLATION_INSIGHTS_SNAPSHOT=<id> uv run --locked ci app`. The pages on the main branch do not change. The week must lie within the stored satellite positions. These begin seven days before the first collection. [Daily maintenance](docs/airflow.md#retention-and-publication-history) retains source rows, collection attempts, daily tags and dated weekly branches for 365 days. Superseded untagged snapshots have a two-day grace period.

**Sampled or complete.** The pages show a week that fits in a browser. The lake holds more, and [Analysis](docs/analysis.md#query-the-full-archive) queries it.

| Data | On the pages | In the lake |
| --- | --- | --- |
| Weather | Latest report of 140 airports per three hours | Every routine report of these airports |
| Lightning | Up to 110 flashes from 20 seconds of every third hour | Every flash from :45 to :05 of each hour, both GOES |
| Storm replay | Every good flash in up to four recent storms and the four saved ones | The same flashes |
| Fire | Strongest NOAA-20 detection per 5° cell per six hours | Every detection of NOAA-20, NOAA-21 and Aqua |
| Earthquakes | Every listed event of magnitude 2.5 or higher | The same, and all magnitudes |
| X-ray flux | Highest minute per 15 minutes, one GOES | Every minute, both GOES |
| Solar wind, magnetic field, particles | Every reading in `atlas.sources("space_weather")`, some as [derived products](#explore-derived-products) | Every reading |
| Volcanoes | Every notice, earthquake and NOAA-20 pixel near a listed volcano | Every U.S. notice |
| State of health, calibration | Per-body SOH dashboard with recorded history and the latest reading of each metric | Mostly one value per hour |

## Explore

Try [the crater of Mount St. Helens](http://127.0.0.1:8766/p/overview/?lat=46.2&lon=-122.18&height_km=7&tilt=65&heading=180) or [an overhead view of Denver International Airport](http://127.0.0.1:8766/p/overview/?lat=39.85&lon=-104.67&height_km=14). Zoom with the wheel over a location or use + and −. **Shift + drag** or right-drag vertically to tilt and horizontally to orbit the target. **Tilt** beside the zoom controls has sliders, an **Overhead** shortcut, and a few example peaks. **Reset view** restores the full globe. The **Earth** button in Space weather opens the same tiled globe. In Volcanology, **View in 3D** opens the selected summit in Overview.

For a camera link, use `lat` and `lon` in signed degrees, `tilt` from 0° (overhead) to 75°, and `heading` clockwise from north. At close range `height_km` gives the distance to the terrain target along the line of sight, with a 4.5 km minimum. The camera rises when necessary to clear a ridge. The elevation readout describes the current mesh at the target and can change as detail arrives. Satellite altitude still uses the WGS84 ellipsoid.

1. Open **Replay** to reveal the timeline. Closing the timeline keeps the clock running during playback. Press **Play** or [open the animated overview](http://127.0.0.1:8766/p/overview/?play=1). The initial frame is 14 hours before the cutoff. Playback loops over seven days at 5× by default. At 1×, each second advances ten minutes. Drag the timeline to pause and seek, or step one hour with the arrows.
2. Open **Settings** below the **3D Globe / 2D Map** switch. Choose **Layers** to select feeds in either view. The globe also offers **Sunlight**, **Clouds** and **True scale**. Each frame includes observations in the preceding 1, 3, 6, 12 or 24 hours, through the displayed time and excluding the lower boundary. The default is six hours. Older points fade. Select a point to pause and inspect its reading, timestamp, coordinates and source.
3. Blue dots show the latest temperature per airport within the window. Purple bolts, orange diamonds and green rings mark individual flashes, thermal detections and earthquakes. Solar X-ray flux has no terrestrial location. Its seven-day trace uses a square-root vertical scale, with a cursor and the latest eligible reading. An empty window means the sample has no reports in that interval.
4. Drag to rotate Earth and scroll to zoom. Use **Settings → Clouds** to show or hide the static cloud overlay. The browser remembers your choice for this origin when storage is available. Switch to **2D Map** to see the same data on Web Mercator tiles. Open **Bodies** and use **Satellites** to hide groups or inspect mission descriptions, reference links, ground tracks, instruments, position and orbit facts. **Ground** adds fixed airport and seismograph locations. **State of Health** opens a separate dashboard for the selected body, retaining the publication or date range. Science links appear under **Related Phenomenologies**. The information button lists sources and sampled rows by UTC day.
5. Open **Phenomenologies** at the right of the toolbar. Narrow windows group the actions under **Menu**. Filter the directory by subject or search for a notebook. **Analysis** opens beside it.

### Analyze a selection in Python

Choose **Analysis** in the toolbar. It opens [a live marimo notebook](notebooks/analysis.py) on the data and time range that the globe shows, and runs Python as you change controls. For example, choose **Space weather**, then **Maximum** over **15 minutes**, and compare **Linear** and **Quadratic** fits. See the [analysis guide](docs/analysis.md) for cross-constellation queries and the editor.

The selection includes the start time and excludes the end. Bins align to UTC clock boundaries. Missing intervals remain gaps and populated intervals have equal weight. Residuals are the observed statistic minus the fitted value. The error uses the same data as the fit. Treat these curves as descriptive baselines. Download all selected observations or the intervals, fitted values and residuals as CSV.

Expand **Start a separate editor from the terminal** for a command that preserves the snapshot, filters and model in a token-protected editor. Change the `summary` cell to compute your own statistic or the `model` cell to try another estimator. Keep the interval index and the `value`, `count`, `trend` and `residual` columns of `results` to reuse the plot and export. The shared [analysis functions](src/constellation_insights/science/analysis.py) also work outside marimo. Saving edits changes the notebook source. Use a copy for an independent experiment.

### Follow the sunlight

In the 3D overview, **Settings → Sunlight** shows the UTC and browser-local times plus the coordinates where the Sun is overhead. **Now** pauses and hides archived layers. **Return to replay** restores the saved frame. Use **Center daylight** or [open the daylight-facing view](http://127.0.0.1:8766/p/overview/?now=1). Enter signed latitude and longitude for the geometric solar elevation at a site. **Use my location** requests browser location only on click. Exact coordinates stay in memory on the device. Online tile requests reveal the area in view to EOX and, for 3D terrain, AWS. See the [calculation and comparison with JPL Horizons](scripts/orbits/SUN.md).

### Explore a spacecraft

Try [SDO in Orbit view](http://127.0.0.1:8766/p/overview/?sat=SDO&view=orbit&play=1). NASA’s Solar Dynamics Observatory follows an inclined geosynchronous orbit. Relative to rotating Earth it traces a [figure eight](https://science.nasa.gov/svs/sdo-figure-8/) about once a day. Compare its **Ground track** with the nearly stationary GOES-19 or the sweeping passes of [GPM Core](http://127.0.0.1:8766/p/overview/?sat=39574&view=orbit&play=1).

Select a spacecraft or its name in the **Satellites** panel. In a WebGL 2 browser the camera flies to the moving vehicle. Drag to look around, scroll to change distance, and use the arrows beside **Earth view** to visit another satellite. The clock slows to 15 simulated seconds per real second for the close-up. **Earth view** restores your overview speed. Deep links can target a spacecraft, such as [GOES-19](http://127.0.0.1:8766/p/overview/?sat=GOES-19) or [NOAA-20](http://127.0.0.1:8766/p/overview/?sat=NOAA-20). Browsers without WebGL 2 use the simpler globe with clickable markers.

Choose **Orbit view** to see one orbital period. The marker, route and moving dot on the ground track use the same Earth-fixed SGP4 estimates. The fainter section shows the remainder of the orbit. The default overview shortens unselected low-orbit paths to keep the fleet legible.

The [constellation registry](constellations/README.md) matches spacecraft by NORAD ID. Agency pages supply the mission description and sensor context. Expand a sensor to see its full name. The orbit period in minutes is 1,440 divided by mean motion in revolutions per day. Inclination comes from the saved orbital elements. The mission panel and ground track stay linked when changing map projections. The small reset icon beside the zoom controls restores the follow camera.

The compact view spreads out low orbits and brings geostationary spacecraft closer. **Settings → True scale** and the follow camera use modeled heights above the [WGS84 ellipsoid](https://earth-info.nga.mil/?action=wgs84&dir=wgs84). At the equator, a height of 35,786 km corresponds to about 6.61 Earth radii from the center. Three.js draws enlarged spacecraft with illustrative shapes and orientations. The 2D map shows the projected ground track.

### Look closer at one subject

The saved storm regions, the volcano catalog and the solar reports are described where they are built: [storms](scripts/observations/STORMS.md), [volcano notices](scripts/observations/VOLCANOES.md), [regional volcano events](scripts/observations/VOLCANO_EVENTS.md) and the [Lightning study](docs/lightning-workspace.md).

### Sample data

The weekly sample contains **19,757 observations** for **December 9, 2026 04:00 UTC through December 16, 2026 04:00 UTC**. Coverage varies by provider. The last VIIRS detection in this sample is on December 15 at 23:58 UTC. The shipped files stay fixed. The pipeline publishes separate snapshots in Icechunk. Coverage gaps remain in the data.

| Notebook | Input | Observations |
| --- | --- | ---: |
| [Weather](notebooks/phenomenologies/weather/notebook.py) | METAR via Iowa Environmental Mesonet, latest temperature per airport per three hours at 140 airports | 7,696 |
| [Lightning](notebooks/phenomenologies/lightning/notebook.py) | NOAA GOES-19 GLM flash radiant energy, up to 110 flashes per sampled 20-second interval | 6,019 |
| [Fire & Thermal Anomalies](notebooks/phenomenologies/fire/notebook.py) | NASA FIRMS NOAA-20 VIIRS power, strongest qualifying detection per 5° cell per six hours | 4,974 |
| [Earthquakes](notebooks/phenomenologies/earthquake/notebook.py) | USGS global earthquakes of magnitude 2.5 or higher | 397 |
| [Space weather](notebooks/phenomenologies/space_weather/notebook.py) | NOAA SWPC GOES X-ray flux, peak one-minute reading per 15 minutes | 671 |

The parent also includes 75 IU seismograph sites via EarthScope. An epicenter is distinct from a reporting station. Thermal anomalies can include industrial sources and volcanoes. Different sampling strategies preclude comparing occurrence rates across notebooks. See [observation provenance and refresh details](scripts/observations/README.md).

The [constellation registry](constellations/README.md) lists ten U.S. spacecraft in six groups. Other groups are switched off with `enabled = false`. Each track uses a single set of public CelesTrak elements propagated with SGP4 at three-minute intervals. The display interpolates directions on a sphere. The readout shows the modeled height above the WGS84 ellipsoid in kilometers regardless of view. **Related notebooks** comes from the constellation registry. A replay link from a reading uses its actual platform field and requires a timestamp inside the track window. See [orbit provenance and limitations](scripts/orbits/README.md).

Earth's Sun direction follows the displayed time. The overview's 3D globe also shows the Sun and Moon at their astronomical positions, sizes and distances using Cesium's ephemerides. Their positions and the Moon's phase follow the same UTC replay clock; they are passive scenery and appear when the camera faces their part of the sky. The twilight shading, cloud cover and sky orientation are illustrative. The star field comes from NASA Goddard’s [Deep Star Maps 2020](https://svs.gsfc.nasa.gov/4851/). Earth uses static Blue Marble and Black Marble imagery, and the separate solar dashboard uses a 2012 NASA JPL STEREO/SDO 304 Å composite. The sampled X-ray measurements are plotted separately. See [image credits, licenses and conversions](src/constellation_insights/assets/textures/CREDITS.md).

## How the notebooks fit together

- [The catalog](src/constellation_insights/config/catalog.py) reads [phenomenology declarations](phenomenologies/README.md). Set `overview` to `"on"`, `"off"` or `"skip"` for a visible, optional or omitted layer. A skipped layer retains its notebook and analysis sources.
- [The data layer](src/constellation_data/storage/store.py) turns the JSON samples into xarray datasets in Zarr v3 groups. One Icechunk commit publishes the batch. The reader pins a snapshot. Each study retains its own units, time coverage and source attributes.
- [The overview](src/constellation_data/overview.py) combines the replay with ground sites, daily coverage and navigation. Each study is a notebook under `notebooks/phenomenologies/` whose own `data.py` reads its data.
- [The figure library](src/constellation_data/plots.py) supplies the same components to notebooks, Studio, and HTML. Overview, Earth dashboards, `plots.earth()` and `plots.replay(atlas, ["weather"], view="globe")` share the CesiumJS globe. The separate Sun + Earth diagram uses Three.js. The renderers and controls live under [assets](src/constellation_insights/assets/). The toolbar, directory and body browser use `navigation.js` and `insights.css`. The briefing and bulletin share `reports.js` and `reports.css`.
- [The application](src/constellation_insights/server/application.py) is one Starlette server. It mounts every notebook of [constellation-insights.toml](constellation-insights.toml) in marimo’s run mode, so each visitor gets a session of their own and can’t edit the source.

### Compose a replay

Use the same pinned reader in each cell. Supply study keys in drawing order. Later layers draw above earlier ones. A standalone replay omits satellites by default and takes its time bounds from the snapshot's orbit coordinates in both modes.

```python
from constellation_data import plots
from constellation_data.storage.store import Atlas

atlas = Atlas()
plots.replay(
    atlas,
    ["weather", "lightning", "fire"],
    view="tiles",
    window_hours=6,
    constellations=["GOES-R", "JPSS"],
)
```

Choose **Include satellites** in [the workshop](notebooks/layers.py) to select published groups. In Python, use `satellites=True` for all of them or pass `constellations` for a subset. The same filter works in `plots.earth(atlas.read("orbits"), constellations=["GOES-R"])`.

To compare a filtered dataset with registered feeds, give it a unique key and reuse or customize a study's appearance. No changes to the registry or JavaScript are required.

```python
from dataclasses import replace
from constellation_insights.config.catalog import STUDIES

quakes = atlas.study("earthquake")
major = plots.Layer(
    "major",
    quakes.isel(obs=quakes.value >= 5),
    replace(STUDIES["earthquake"], title="Magnitude 5+"),
)
plots.replay(atlas, ["weather", major, "space_weather"], view="globe")
```

Use `mode="events"` for discrete observations, `"stations"` to group by station label, or `"series"` for a time trace. For spatial data, choose a `symbol` of `"dot"`, `"bolt"`, `"diamond"` or `"ring"`. The [shared time selection code](src/constellation_insights/assets/replay.js) runs in the browser, so scrubbing does not rerun the notebook.

The standalone storm viewer shares the dashboard's player, tail controls and tile map. You can optionally pass a filtered `data=atlas.storms().isel(...)` dataset to limit the available observations.

```python
plots.storm_replay(atlas, storm="cochabamba", tail_minutes=5, speed=60)
```

### Reuse a plot

Each call returns a figure. Leave it as the last expression in a marimo cell or combine figures with `mo.vstack`. To use a single figure elsewhere, save its `.document()` string.

```python
from constellation_data import plots
from constellation_data.storage.store import Atlas

atlas = Atlas()
quakes = atlas.study("earthquake")
large = quakes.isel(obs=quakes.value >= 5)
weekly = plots.dashboard(atlas, "earthquake", large)
plots.story(weekly)
plots.earth(atlas.read("orbits"), points=large, center=(20, -160))
plots.tiles(large, color="#61dfb6")
plots.sun()
plots.sun_earth()
plots.solar_disk(atlas, autoplay=True, hours_per_second=2, tail_hours=6)
plots.volcanology(atlas, volcano="kilauea", radius_km=25, window_hours=24)
plots.chart(large, "histogram")
plots.chart(atlas.study("space_weather"), "timeseries")
```

### Read and combine data

| Zarr group | Dimensions | Variables and coordinates |
| --- | --- | --- |
| `observations/<study>` | `obs` | UTC time, value, label, optional latitude, longitude, platform, earthquake depth and event URL |
| `solar/flares`, `solar/regions`, `solar/forecast` | `flare`, `report`, `day` | Flare events, dated active-region reports and issued predictions, available together via `atlas.solar()` |
| `derived/<id>/<version>` | `time` or `obs` | Interval summaries or indexed flashes with algorithm metadata, listed by `atlas.products()` |
| `volcanology/reports` | `report` | Volcano catalog, USGS publications, summaries, source links and site associations |
| `volcanology/fire`, `volcanology/earthquake` | `obs` | Regional thermal pixels and earthquake epicenters, including small earthquakes |
| `storms` | `obs` | Optical flash readings, time, latitude, longitude, storm ID and region catalog |
| `orbits` | `satellite × time` | Longitude, latitude, altitude in km, catalog metadata and original elements |
| `stations` | `station` | Name, code and coordinates |

```python
coverage = atlas.daily_counts(["fire", "lightning", "weather"])
flashes = atlas.link_orbits(atlas.study("lightning"))
available = flashes.isel(obs=flashes.replayable)
goes = atlas.read("orbits").sel(satellite="60133")
```

`daily_counts` performs an outer join on UTC day, preserving gaps. Avoid joining unrelated observations by their positional `obs` index. For physical comparisons choose compatible temporal and spatial bins, units, and quality criteria first. The bundled samples are small. For full satellite rasters, add separate chunked xarray groups with native grid coordinates and select a bounded time window and map extent before sending data to a figure.

### Refresh or pin a snapshot

The [pipeline](#run-with-live-data) is the normal way to get new data. The older [refresh job](src/constellation_data/publishing/jobs.py) downloads one week directly, without the lake. It has no state of health and none of the added feeds. It also restores the bundled sample.

| Purpose | Command |
| --- | --- |
| Check the saved batch offline in memory | `uv run --locked constellation-insights refresh --from-dir data --dry-run` |
| Republish the saved week with registry edits | `uv run --locked constellation-insights refresh --from-dir data` |
| Collect and validate the current week in memory | `uv run --locked constellation-insights refresh --dry-run` |
| Collect and publish the current week | `uv run --locked constellation-insights refresh` |

The job defaults to the latest whole UTC hour. It stages the feeds privately, checks window alignment and required inputs, attaches mission metadata by NORAD ID, and commits changed groups together. The storm examples stay fixed. The files in `data/` remain available for offline use. Missing tracks, failed collectors and invalid batches fail the job and leave the last publication available. Repeating identical inputs reuses the same snapshot. Providers can revise readings, so a repeat download for the same hour may publish a correction.

With published data, visible pages check `/api/snapshot` every minute. An untouched Overview reloads on a new snapshot. After interaction or in a notebook, **Load new data** lets you choose when to reload. Notebooks opened in the editor can use [watch_snapshots](src/constellation_data/storage/live.py) to follow new publications.

To reproduce a result, use `Atlas(snapshot="…")` or launch with `CONSTELLATION_INSIGHTS_STORAGE=collected CONSTELLATION_INSIGHTS_SNAPSHOT=<id> uv run --locked ci app`. The explicit `constellation-insights ingest` command can restore an older bundled sample over the latest publication. Prefer `pipeline run` or `publish` for regular jobs because they never replace a newer week on the main branch.

### Schedule with Airflow

Use [the Airflow 3 DAGs](dags/constellation.py) and [deployment and backfill instructions](docs/airflow.md). The poll task runs `constellation-insights pipeline run --once --no-publish` every five minutes and skips sources that are not due. Publication reads only the stored data. The examples below describe an alternative local deployment.

For the older refresh, run one task from the checkout with `uv` available and the same absolute `CONSTELLATION_INSIGHTS_STORE` path as the dashboard. The local default is `.local/atlas`. Supply the scheduled interval end in UTC as an environment variable, aligned to a whole hour.

```sh
uv run --locked constellation-insights refresh --end "$INTERVAL_END"
```

For a Python task running in the project environment, call `constellation_data.publishing.jobs.refresh(end=interval_end)` with an aware datetime. The CLI writes progress to stderr and a JSON result containing `snapshot`, `changed` and `end` to stdout. Failures exit nonzero. Keep the same cutoff on retry. Use a single active run and disable historical catchup because several providers only offer a rolling window. The weekly refresh fetches the full sample, including the orbit feeds. Choose a cadence that respects provider limits. Display checks never contact the science providers.

The local writer uses a POSIX file lock. Run the publisher on the same host as the reader and initialize the repository before scheduling. Distributed workers need shared storage with safe commits or a separate single publisher.

### Extend the tree

- **Derived product** — Add a [versioned algorithm](algorithms/README.md), list the science pages where it belongs and run `constellation-insights derive`. The next refresh also publishes any affected products alongside their inputs.
- **Constellation** — Add a [constellation package](constellations/README.md), add its folder name to `constellations` in [constellation-insights.toml](constellation-insights.toml) and validate. Positions arrive with the next CelesTrak collection, within six hours. The collector, sources panel, models, replay and links read the same definitions.
- **Study** — Add a [phenomenology TOML file](phenomenologies/README.md) and its sample feed. Create its notebook with `uv run ci dev <key>`. Register [related notebooks](constellations/README.md#related-phenomenologies) on the relevant missions. Validate the catalog, ingest the data and restart the server.
- **New data in one notebook** — Read it in the study's own `data.py`, from S3, a network share or anywhere else. Follow [Bring data into a notebook](docs/data.md).
- **New provider for the weekly publication** — Add `sources/<id>/source.toml`, then an entry in `FEEDS` of [weekly.py](src/constellation_data/publishing/weekly.py) to bring a column to the pages. Each sample of a batch carries title, agency, source URL, description, variable, unit and records. Each record needs an offset-aware timestamp, a finite numeric value, a label and both coordinates or two nulls. An optional platform name must match the orbit catalog for replay links.
- **Additional analysis** — For another view over an existing dataset, import the shared reader and plots in a new marimo notebook. To publish a new presentation of an existing notebook, add a named Studio view and project its existing outputs.

The offline browser dependencies include [CesiumJS 1.148.1](src/constellation_insights/assets/vendor/cesium.LICENSE), [Three.js 0.187.0](src/constellation_insights/assets/vendor/three.LICENSE), [Leaflet 1.9.4](src/constellation_insights/assets/vendor/leaflet.LICENSE), [Lucide 1.92.0 icons](src/constellation_insights/assets/vendor/lucide.LICENSE), [Inter via Fontsource 5.3.2](src/constellation_insights/assets/vendor/inter.LICENSE), and [Natural Earth boundaries](src/constellation_insights/assets/borders.js). Keep their notices and imagery credits when redistributing.
