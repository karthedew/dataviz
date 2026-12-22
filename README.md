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

## Weekly application

Replay a week of weather, lightning, fire, earthquakes and solar X-ray observations alongside estimated satellite tracks. The CesiumJS globe and the 2D Leaflet map share the same clock, layer selection and trailing window. Open a science notebook for individual readings and their distributions.

## Explore

| Level | What you can do |
| --- | --- |
| [Constellation view](notebooks/overview.py) | Use the sidebar icon beside the title to open or close **Bodies**. On desktop, hover over the icon or the map’s left edge for a preview. Click the icon to keep it open or press Escape to close it. On phones the sidebar fills the available width. Choose **Settings → Layers** to combine observations on the globe or tiled map. Use the eye icon to hide floating controls and Escape to restore them. Click the title to return here. |
| [Phenomenologies](phenomenologies/README.md) | Open **Observations** to explore measurements and replay events. Switch to **Briefing** for three slides or **Bulletin** for a printable report. [Studio](notebooks/studio/README.md) exposes the same named views. |
| [State of Health](notebooks/soh/README.md) | Open a satellite’s **State of Health** link from Bodies. The weekly server shows recorded engineering history and instrument calibration with the generic notebook. In `ci app`, each satellite’s own grid appears below a common header. |
| [Analysis](docs/analysis.md) | Carry the selected data to Python, compare groups and bodies on one snapshot, run new aggregations and open a local authenticated marimo editor. |

The [constellation registry](constellations/README.md) describes bodies and their instruments. Each of the ten enabled satellites has its own [SOH notebook](notebooks/soh/README.md), a grid that `ci app` shows at `/soh/<NORAD ID>/`. The weekly server’s State of Health page runs the generic notebook for every body. [Live data](#run-with-live-data) includes engineering readings for these satellites and the airports. The bundled sample has none; the notebooks show explicit empty states and still open when a satellite’s track is absent. Calibration registers are read-only.

## Run from this checkout

Use Python 3.14 and [uv](https://docs.astral.sh/uv/). On a new checkout, the first command installs the locked dependencies, initializes a local Icechunk repository from the included samples and serves the atlas on [127.0.0.1:8765](http://127.0.0.1:8765/). The samples are one fixed week. For current data, [run the pipeline](#run-with-live-data) beside the server. Add `--port 8766` to serve alongside an earlier session.

```sh
uv run --locked constellation-insights serve
```

| Task | Command |
| --- | --- |
| Open the parent in the marimo editor with Studio | `uv run marimo edit notebooks/overview.py --watch` |
| Serve the parent through Studio | `uv run marimo run notebooks/overview.py` |
| Check constellation and algorithm definitions offline | `uv run --locked constellation-insights validate` |
| Publish updated algorithms on the stored observations | `uv run --locked constellation-insights derive` |
| Collect all sources and publish every hour | `uv run --locked constellation-insights pipeline run` |
| Publish one week of the collected data, without network | `uv run --locked constellation-insights publish` |
| Compose a replay in marimo | `uv run marimo edit notebooks/layers.py` |
| Work with a reactive science notebook | `uv run marimo edit notebooks/weather.py --watch` |
| Edit a satellite’s SOH notebook | `uv run ci dev notebooks/soh/goes_19/notebook.py` |
| Change the aggregation or model in Python | `uv run --locked marimo edit notebooks/analysis.py -- --study=space_weather` |
| Produce a self-contained HTML file | `uv run constellation-insights export --output .local/orbital.html` |
| Download and build all twelve NASA Blue Marble months | `uv run scripts/imagery/blue_marble.py --all --download` |
| Run the Python and JavaScript tests | `uv run pytest -q`, `node --test --test-isolation=none tests/*.test.cjs` |
| Check the notebooks and source | `uv run ci check`, `uv run ruff check`, `uv run ruff format --check` |

Run these in the project environment. The notebooks import the editable Python package in this checkout. The included imagery, plots and observations work offline. Both Earth views load finer [Sentinel-2 imagery](src/constellation_insights/assets/tiles.md) from EOX at levels 5–14. With WebGL 2, **3D Globe** also loads [Mapzen elevation tiles](https://registry.opendata.aws/terrain-tiles/) from AWS. Neither service requires an API key. The globe uses bundled NASA imagery and a smooth WGS84 surface offline.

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
from constellation_insights.ui import plots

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
  uv run --locked constellation-insights serve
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
  uv run --offline --locked constellation-insights serve
```

Open [the app](http://127.0.0.1:8765/) and choose **Places → View offline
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
uv run --locked constellation-insights serve            # in a second terminal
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

**Past weeks.** `publish --end` puts a week that ended earlier on its own branch, such as `week-2026-12-17T14Z`, and prints its snapshot ID. Open it with `Atlas(snapshot="<id>")` or `CONSTELLATION_INSIGHTS_SNAPSHOT=<id> uv run --locked constellation-insights serve --port 8766`. The pages on the main branch do not change. The week must lie within the stored satellite positions. These begin seven days before the first collection. [Daily maintenance](docs/airflow.md#retention-and-publication-history) retains source rows, collection attempts, daily tags and dated weekly branches for 365 days. Superseded untagged snapshots have a two-day grace period.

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

Try [the crater of Mount St. Helens](http://127.0.0.1:8765/?lat=46.2&lon=-122.18&height_km=7&tilt=65&heading=180) or [an overhead view of Denver International Airport](http://127.0.0.1:8765/?lat=39.85&lon=-104.67&height_km=14). Zoom with the wheel over a location or use + and −. **Shift + drag** or right-drag vertically to tilt and horizontally to orbit the target. **Tilt** beside the zoom controls has sliders, an **Overhead** shortcut, and a few example peaks. **Reset view** restores the full globe. The **Earth** button in Space weather opens the same tiled globe. In Volcanology, **View in 3D** opens the selected summit in Overview.

For a camera link, use `lat` and `lon` in signed degrees, `tilt` from 0° (overhead) to 75°, and `heading` clockwise from north. At close range `height_km` gives the distance to the terrain target along the line of sight, with a 4.5 km minimum. The camera rises when necessary to clear a ridge. The elevation readout describes the current mesh at the target and can change as detail arrives. Satellite altitude still uses the WGS84 ellipsoid.

1. Open **Replay** to reveal the timeline. Closing the timeline keeps the clock running during playback. Press **Play** or [open the animated overview](http://127.0.0.1:8765/?play=1). The initial frame is 14 hours before the cutoff. Playback loops over seven days at 5× by default. At 1×, each second advances ten minutes. Drag the timeline to pause and seek, or step one hour with the arrows.
2. Open **Settings** below the **3D Globe / 2D Map** switch. Choose **Layers** to select feeds in either view. The globe also offers **Sunlight**, **Clouds** and **True scale**. Each frame includes observations in the preceding 1, 3, 6, 12 or 24 hours, through the displayed time and excluding the lower boundary. The default is six hours. Older points fade. Select a point to pause and inspect its reading, timestamp, coordinates and source.
3. Blue dots show the latest temperature per airport within the window. Purple bolts, orange diamonds and green rings mark individual flashes, thermal detections and earthquakes. Solar X-ray flux has no terrestrial location. Its seven-day trace uses a square-root vertical scale, with a cursor and the latest eligible reading. An empty window means the sample has no reports in that interval.
4. Drag to rotate Earth and scroll to zoom. Use **Settings → Clouds** to show or hide the static cloud overlay. The browser remembers your choice for this origin when storage is available. Switch to **2D Map** to see the same data on Web Mercator tiles. Open **Bodies** and use **Satellites** to hide groups or inspect mission descriptions, reference links, ground tracks, instruments, position and orbit facts. **Ground** adds fixed airport and seismograph locations. **State of Health** opens a separate dashboard for the selected body, retaining the publication or date range. Science links appear under **Related Phenomenologies**. The information button lists sources and sampled rows by UTC day.
5. Open **Phenomenologies** at the right of the toolbar. Narrow windows group the actions under **Menu**. Filter the directory by subject or search for a notebook, event or instrument. Select **Findings** to explore paired airport temperatures, concentration of flash energy, repeated thermal detections, earthquake frequency by magnitude or earthquake density near volcanic summits. The standalone marimo notebooks also let you recompute an xarray subset.
6. Scroll below any of the six science dashboards or choose **Scroll to science plots**. Compare temperature by latitude, flash energy by solar hour, thermal detections by time of day, magnitude by focal depth, flare classes or reports around each volcano. These plots keep the weekly sample in view as you change map controls. Storm replay compares the saved regional windows.

### Share the current selection

From **Observations**, set a minimum, inspect an individual reading or open a specialized view. For example, choose [Lightning → Observations → Events](http://127.0.0.1:8765/lightning/?view=observations&tab=events) in the right-side **Lightning explorer**, select a region or a derived cluster and open **Bulletin**. The report uses that storm's flashes and minute counts. Select a summit and radius in Volcanology for regional findings, or filter the flare catalog in Space Weather for a solar-event report. **Briefing** uses the same data. Advance with the arrow buttons or the left and right arrow keys.

On weekly dashboards, the UTC median, quartiles and outlier screen respond to the minimum filter. A flagged point is a reason to inspect the observation. Coverage, sensor characteristics and the sampling method all affect the distribution.

### Explore derived products

Choose **Products** on any of the six science dashboards. Overview stays focused on sources. Open **Inputs and parameters** to check the algorithm, version, source groups and snapshot. Products use the whole published input sample before page filters. For interval plots, move the cursor or choose **Lowest** or **Highest** to see values and record counts. Gaps indicate empty intervals.

On [Lightning](http://127.0.0.1:8765/lightning/), switch between **Median flash energy** and **Lightning clusters**. Select a cluster to replay its flashes. The detection algorithm runs on the regions of the storm replay. The weekly overview's short GLM samples are too sparse for continuous storm tracking.

On the local server, **Analyze** opens the selected series or cluster in marimo with the snapshot and algorithm version pinned. Reaggregating a series summarizes the populated product intervals, each with equal weight. For observation-level models, open the original observations instead. See [how to publish another algorithm](algorithms/README.md).

### Read the weekly story

Switch from **Observations** to **Story** in Weather, Fire, Earthquakes or Space weather. Lightning keeps measurements and storm replay together under **Observations**, using the **Measurements** and **Events** tabs in **Lightning explorer**. Its collapse and expand controls stay on the right. The [Earthquake story](http://127.0.0.1:8765/earthquake/?view=story) opens with the daily counts. Scroll the narrative or follow the link below a chart to move to the next chapter. [The depth chapter](http://127.0.0.1:8765/earthquake/?view=story&chapter=3) starts with events at least 300 km deep.

- Select a bar to update the map and comparison plot. **Show all** restores the notebook sample. The dots in color represent the current selection. Faint points keep other observations visible for comparison. Click a point or use the arrow keys on the plot and press Enter to inspect it. The outlined point starts at the highest reading and follows your selection. Earth’s illumination uses that reading’s timestamp.
- The earthquake plot compares depth and magnitude. Depth increases downward, including the [negative values in the USGS catalog](scripts/observations/README.md#earthquake-depths). Older snapshots without depth use latitude. Weather compares temperatures by latitude. Thermal power and flash energy use log scales by latitude when all values are positive. Solar X-ray flux uses time. Full values appear on hover.
- The notebook computes the [chapter summaries and observation groups](src/constellation_insights/science/stories.py) from the same rows as the dashboard. Each story uses the notebook filter. The dashboard’s minimum applies to Observations and its reports. Story uses its own group selection. **Analysis** opens the active story group on the same snapshot, with a checkbox to restore all readings. The editor command includes the story group when it is selected.
- The [Earthquake notebook](notebooks/earthquake.py) also registers **Story** alongside the three shared Studio views. Open it with `uv run --locked marimo edit notebooks/earthquake.py`. In another notebook, `plots.story(dashboard)` opens the same narrative layout for a supported weekly figure. The [Studio example](https://marimo-team.github.io/marimo-studio/examples/earthquakes?view=story) inspired the linked chapters.

### Analyze a selection in Python

Choose **Analysis** on the overview or a science dashboard. The link opens [a live marimo notebook](notebooks/analysis.py) using the same Icechunk snapshot. The supported handoffs include an observation or threshold, a story group, a storm or derived product, a volcano search and a solar flare. See the [analysis guide](docs/analysis.md) for cross-constellation queries and editor setup. The notebook runs Python as you change controls. For example, open **Space weather**, choose **Maximum** over **15 minutes**, then compare **Linear** and **Quadratic** fits. Try **Median** over **6 hours** to see how aggregation affects the result.

The selection includes the start time and excludes the end. Bins align to UTC clock boundaries. Missing intervals remain gaps and populated intervals have equal weight. Residuals are the observed statistic minus the fitted value. The error uses the same data as the fit. Treat these curves as descriptive baselines. Download all selected observations or the intervals, fitted values and residuals as CSV.

Expand **Start a separate editor from the terminal** for a command that preserves the snapshot, filters and model in a token-protected editor. Change the `summary` cell to compute your own statistic or the `model` cell to try another estimator. Keep the interval index and the `value`, `count`, `trend` and `residual` columns of `results` to reuse the plot and export. The shared [analysis functions](src/constellation_insights/science/analysis.py) also work outside marimo. Saving edits changes the notebook source. Use a copy for an independent experiment.

### Compare sunlight and space weather

In the 3D overview, **Settings → Sunlight** shows the UTC and browser-local times plus the coordinates where the Sun is overhead. **Now** pauses and hides archived layers. **Return to replay** restores the saved frame. Use **Center daylight** or [open the daylight-facing view](http://127.0.0.1:8765/?now=1). Enter signed latitude and longitude for the geometric solar elevation at a site. **Use my location** requests browser location only on click. Exact coordinates stay in memory on the device. Online tile requests reveal the area in view to EOX and, for 3D terrain, AWS. See the [calculation and comparison with JPL Horizons](scripts/orbits/SUN.md).

**Space weather → Observations** starts with seven daily forecast cards. **Max Kp** is the highest planetary index forecast for that UTC date. NOAA’s three-day forecast takes priority for matching dates. The [27-day outlook](https://services.swpc.noaa.gov/text/27-day-outlook.txt) fills the rest.

The **Planetary Kp** plot below the cards compares [measured three-hour Kp](https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json) in teal, NOAA’s three-day forecast in gold and the full outlook’s daily maxima in purple. The bundled week and older snapshots with only daily forecast peaks label those as daily maxima. The [NOAA geomagnetic storm levels](https://www.swpc.noaa.gov/noaa-scales-explanation) G1 through G5 start at Kp 5, 6, 7, 8 and 9 respectively.

#### Inspect flares and the forecast

Open the [seven-day solar replay](http://127.0.0.1:8765/space_weather/?view=observations&play=1). Flares pulse at their reported X-ray peaks. Set **Flare tail** to 1, 3, 6, 12 or 24 hours to control how long markers remain visible. Select a row to pause at its peak, or select a sunspot group to inspect the nearest dated report.

The north-up solar disk is schematic. The replay interpolates active-region centers between consecutive daily NOAA reports, leaving gaps when a day is missing. It estimates up to 24 hours of motion at either end of a track using [latitude-dependent solar rotation](https://repository.library.noaa.gov/view/noaa/66661/noaa_66661_DS1.pdf#page=56). The surface texture and spot sizes are illustrative.

Choose **All flares** to return to the [catalog](http://127.0.0.1:8765/space_weather/?view=observations). Filter by UTC date or location source. Click a shared marker again to cycle through its events. The catalog combines coordinates from the times of the reports, so a rotating region can appear at several longitudes.

- **Filled dots** use [NOAA SWPC event coordinates](https://services.swpc.noaa.gov/json/edited_events.json) from the X-ray report or an optical report matching the event, peak and region.
- **Hollow rings** mark the nearest [daily center of the assigned NOAA region](https://services.swpc.noaa.gov/json/solar_regions.json) within 24 hours of peak. These are approximate positions. Events without either location remain in the list.
- When available, the dated region report gives the spot count, group area in millionths of a solar hemisphere, spot classification and magnetic class. A flare position alone does not identify a sunspot group.
- The [three-day probabilities](https://services.swpc.noaa.gov/text/3-day-solar-geomag-predictions.txt) apply to the whole Sun. The daily peak Kp uses the largest three-hour value from the [geomagnetic outlook](https://services.swpc.noaa.gov/text/3-day-forecast.txt) for that UTC date. The two bulletins have separate issue times. The forecast stays fixed when you select historical flares.
- **Flares by class** and **Daily flare activity** count all catalog peaks in the week, including unlocated events. A, B, C, M and X appear even for zero counts. Asterisks mark partial UTC days.
- **Cumulative flares above each peak flux** plots the number of flares at or above each distinct peak flux on logarithmic axes. Tied peaks count together. With at least three thresholds, the dashed line fits `log₁₀ N(≥F) = a − β log₁₀ F` by least squares, weighting each threshold equally. R² describes the fit in log space.
- **Speed and Bz** averages the available solar wind speed and north–south magnetic field readings independently in ten-minute UTC intervals. Move the pointer or use the arrow keys to compare both at the same time. Negative GSM Bz points south. Missing intervals appear as gaps.

Live publications take flares, regions and the forecast from the lake. The bundled flare sample ends on December 16, 2026 at 14:00 UTC, ten hours later than the bundled weekly X-ray and solar wind samples. The [Space weather notebook](notebooks/space_weather.py) exposes `flares`, `sunspot_regions`, `forecast`, `measured_kp`, `weekly_kp`, `three_hour_kp`, `kp_outlook`, `solar_wind` and `imf_bz` as xarray datasets independent of the X-ray filter. For an older store without these groups, publish a new snapshot to add them.

### Explore a spacecraft

Try [SDO in Orbit view](http://127.0.0.1:8765/?sat=SDO&view=orbit&play=1). NASA’s Solar Dynamics Observatory follows an inclined geosynchronous orbit. Relative to rotating Earth it traces a [figure eight](https://science.nasa.gov/svs/sdo-figure-8/) about once a day. Compare its **Ground track** with the nearly stationary GOES-19 or the sweeping passes of [GPM Core](http://127.0.0.1:8765/?sat=39574&view=orbit&play=1).

Select a spacecraft or its name in the **Satellites** panel. In a WebGL 2 browser the camera flies to the moving vehicle. Drag to look around, scroll to change distance, and use the arrows beside **Earth view** to visit another satellite. The clock slows to 15 simulated seconds per real second for the close-up. **Earth view** restores your overview speed. Deep links can target a spacecraft, such as [GOES-19](http://127.0.0.1:8765/?sat=GOES-19) or [NOAA-20](http://127.0.0.1:8765/?sat=NOAA-20). Browsers without WebGL 2 use the simpler globe with clickable markers.

Choose **Orbit view** to see one orbital period. The marker, route and moving dot on the ground track use the same Earth-fixed SGP4 estimates. The fainter section shows the remainder of the orbit. The default overview shortens unselected low-orbit paths to keep the fleet legible.

The [constellation registry](constellations/README.md) matches spacecraft by NORAD ID. Agency pages supply the mission description and sensor context. Expand a sensor to see its full name. The orbit period in minutes is 1,440 divided by mean motion in revolutions per day. Inclination comes from the saved orbital elements. The mission panel and ground track stay linked when changing map projections. The small reset icon beside the zoom controls restores the follow camera.

The compact view spreads out low orbits and brings geostationary spacecraft closer. **Settings → True scale** and the follow camera use modeled heights above the [WGS84 ellipsoid](https://earth-info.nga.mil/?action=wgs84&dir=wgs84). At the equator, a height of 35,786 km corresponds to about 6.61 Earth radii from the center. Three.js draws enlarged spacecraft with illustrative shapes and orientations. The 2D map shows the projected ground track.

### Replay a thunderstorm

Open [Lightning](notebooks/lightning.py), stay on **Observations**, choose **Events** in **Lightning explorer**, then pick a **Storm region**. Four saved regions contain **4,246 GOES-19 flashes** recorded on December 15, 2026, from 07:00 to 08:00 UTC. With live data, up to four recent storms seen by GOES-19 or GOES-18 come first, named by their coordinates. Their windows last 20 minutes or less, because lightning is collected from :45 to :05 of each hour. All regions are fixed geographic windows around active clusters. Each can contain several cells. NOAA's [Geostationary Lightning Mapper](https://www.nssl.noaa.gov/education/svrwx101/lightning/detection/) records optical flashes, including in-cloud lightning. The centers do not establish ground impact locations.

- Press **Play** or drag along the minute chart. Storm playback defaults to 60×, one simulated minute per second, and goes up to 240×. The initial pulse lasts 1.2 display seconds or until the tail expires, whichever comes first. Use the arrow keys on the chart to move one second or Shift with an arrow to move one minute.
- Each dot appears at its flash's first event, then fades and disappears after **1, 5, 15 or 60 minutes**. Click it to see the original timestamp, coordinates and radiant energy. Use **Show at first event** to rewind to that instant. Counts cover the selected region, including flashes outside a zoomed viewport.
- The **Observations** tab uses the separate, lower-cadence dataset from the overview. Weekly refreshes leave the detailed cases intact. See the [storm data and rebuild instructions](scripts/observations/STORMS.md).

### Replay a volcano

Open [Volcanology](http://127.0.0.1:8765/volcanology/) or select a nearby thermal or earthquake observation and follow its volcano replay link. The [marimo notebook](notebooks/volcanology.py) opens on Kīlauea at the strongest sampled thermal reading. Use **Restart** and **Play** for the full seven days, or [start at the beginning](http://127.0.0.1:8765/volcanology/?volcano=kilauea&play=1). Changing volcanoes preserves the current UTC time.

- The dashed circle sets the search radius from the catalog location. Choose 5, 10, 25 or 50 km. The two observation counts cover the trailing window. Click a count to browse the records or a map marker to inspect the satellite pixel or earthquake. Proximity alone cannot determine the cause.
- The three tracks span the week. Toggle a layer with its label, click a mark to seek, or drag the cursor. Use left and right arrows for one hour or Shift with either arrow for one day. Orange bars show the maximum pixel power in MW each hour. Green bars count earthquakes by hour. Heights use a square-root scale. Gold diamonds mark USGS issue times.
- The panel shows the last publication available at the replay time. Step through reports with the arrows or open the archive to jump to any report. A publication can describe activity that began earlier. Check the linked original for the full account.
- The bundled [regional data](scripts/observations/VOLCANO_EVENTS.md) include **430** thermal pixels and **90** earthquakes across seven 50 km areas. The [USGS archive](scripts/observations/VOLCANOES.md) contains **15** distinct publications, including regional and routine monitoring updates. Areas overlap and a report can cover more than one site. The FIRMS feed ended 20 minutes before the saved cutoff. An empty interval does not imply quiet conditions.
- In the editor, the notebook controls populate the xarray datasets `thermal`, `earthquakes` and `reports`. The map has independent browser controls. If a snapshot lacks regional observations for the replay week, the dashboard falls back to the sparser global samples for that feed. The data information panel identifies each source.

### Sample data

The weekly sample contains **19,757 observations** for **December 9, 2026 04:00 UTC through December 16, 2026 04:00 UTC**. Coverage varies by provider. The last VIIRS detection in this sample is on December 15 at 23:58 UTC. The shipped files stay fixed. The pipeline publishes separate snapshots in Icechunk. Coverage gaps remain in the data.

| Notebook | Input | Observations |
| --- | --- | ---: |
| [Weather](notebooks/weather.py) | METAR via Iowa Environmental Mesonet, latest temperature per airport per three hours at 140 airports | 7,696 |
| [Lightning](notebooks/lightning.py) | NOAA GOES-19 GLM flash radiant energy, up to 110 flashes per sampled 20-second interval | 6,019 |
| [Fire & Thermal Anomalies](notebooks/fire.py) | NASA FIRMS NOAA-20 VIIRS power, strongest qualifying detection per 5° cell per six hours | 4,974 |
| [Earthquakes](notebooks/earthquake.py) | USGS global earthquakes of magnitude 2.5 or higher | 397 |
| [Space weather](notebooks/space_weather.py) | NOAA SWPC GOES X-ray flux, peak one-minute reading per 15 minutes | 671 |

The parent also includes 75 IU seismograph sites via EarthScope. An epicenter is distinct from a reporting station. Thermal anomalies can include industrial sources and volcanoes. Different sampling strategies preclude comparing occurrence rates across notebooks. See [observation provenance and refresh details](scripts/observations/README.md).

The [constellation registry](constellations/README.md) lists ten U.S. spacecraft in six groups. Other groups are switched off with `enabled = false`. Each track uses a single set of public CelesTrak elements propagated with SGP4 at three-minute intervals. The display interpolates directions on a sphere. The readout shows the modeled height above the WGS84 ellipsoid in kilometers regardless of view. **Related notebooks** comes from the constellation registry. A replay link from a reading uses its actual platform field and requires a timestamp inside the track window. See [orbit provenance and limitations](scripts/orbits/README.md).

Earth's Sun direction follows the displayed time. The overview's 3D globe also shows the Sun and Moon at their astronomical positions, sizes and distances using Cesium's ephemerides. Their positions and the Moon's phase follow the same UTC replay clock; they are passive scenery and appear when the camera faces their part of the sky. The twilight shading, cloud cover and sky orientation are illustrative. The star field comes from NASA Goddard’s [Deep Star Maps 2020](https://svs.gsfc.nasa.gov/4851/). Earth uses static Blue Marble and Black Marble imagery, and the separate solar dashboard uses a 2012 NASA JPL STEREO/SDO 304 Å composite. The sampled X-ray measurements are plotted separately. See [image credits, licenses and conversions](src/constellation_insights/assets/textures/CREDITS.md).

## How the notebooks fit together

- [The catalog](src/constellation_insights/config/catalog.py) reads [phenomenology declarations](phenomenologies/README.md). Set `overview` to `"on"`, `"off"` or `"skip"` for a visible, optional or omitted layer. A skipped layer retains its notebook and analysis sources.
- [The data layer](src/constellation_insights/storage/store.py) turns the JSON samples into xarray datasets in Zarr v3 groups. One Icechunk commit publishes the batch. The reader pins a snapshot. Each study retains its own units, time coverage and source attributes.
- [The overview](notebooks/overview.py) combines the replay with ground sites, daily coverage and navigation. Its [Studio view](notebooks/studio/overview/atlas/index.html) projects the named Python figure. Five child notebooks define their own filters and call the same dashboard builder. Volcanology combines two regional feeds with a publication archive. The registry keeps the list of navigable pages separate from the underlying observation feeds. The separate [layer workshop](notebooks/layers.py) demonstrates reactive composition with the same replay component.
- [The figure library](src/constellation_insights/ui/plots.py) supplies the same components to notebooks, Studio, and HTML. Overview, Earth dashboards, `plots.earth()` and `plots.replay(atlas, ["weather"], view="globe")` share the CesiumJS globe. The separate Sun + Earth diagram uses Three.js. The renderers and controls live under [assets](src/constellation_insights/assets/). The toolbar, directory and body browser use `navigation.js` and `insights.css`. The briefing and bulletin share `reports.js` and `reports.css`.
- [The local server](src/constellation_insights/cli/legacy.py) executes the registered dashboard graphs at startup and on a new publication with a shared reader using `app.run(defs=...)`. Browser JavaScript handles camera movement, replay, filtering and charts. The server mounts [marimo in run mode](https://docs.marimo.io/guides/deploying/programmatically/) at `/analysis/` with an independent Python session per visitor. Edit mode runs separately. In a single embedded notebook, sibling dashboards switch inside the frame. The offline HTML export includes all registered dashboard results. Embedded and exported figures omit the link to the live analysis server.

### Compose a replay

Use the same pinned reader in each cell. Supply study keys in drawing order. Later layers draw above earlier ones. A standalone replay omits satellites by default and takes its time bounds from the snapshot's orbit coordinates in both modes.

```python
from constellation_insights.ui import plots
from constellation_insights.storage.store import Atlas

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
from constellation_insights.ui import plots
from constellation_insights.storage.store import Atlas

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

The [pipeline](#run-with-live-data) is the normal way to get new data. The older [refresh job](src/constellation_insights/publishing/jobs.py) downloads one week directly, without the lake. It has no state of health and none of the added feeds. It also restores the bundled sample.

| Purpose | Command |
| --- | --- |
| Check the saved batch offline in memory | `uv run --locked constellation-insights refresh --from-dir data --dry-run` |
| Republish the saved week with registry edits | `uv run --locked constellation-insights refresh --from-dir data` |
| Collect and validate the current week in memory | `uv run --locked constellation-insights refresh --dry-run` |
| Collect and publish the current week | `uv run --locked constellation-insights refresh` |

The job defaults to the latest whole UTC hour. It stages the feeds privately, checks window alignment and required inputs, attaches mission metadata by NORAD ID, and commits changed groups together. The storm examples stay fixed. The files in `data/` remain available for offline use. Missing tracks, failed collectors and invalid batches fail the job and leave the last publication available. Repeating identical inputs reuses the same snapshot. Providers can revise readings, so a repeat download for the same hour may publish a correction.

The server checks the branch on requests and swaps all registered pages after a successful render. Visible pages check `/api/snapshot` every minute. Untouched pages reload on a new snapshot. After interaction or during playback, **Load new data** lets you choose when to reload. Reloading retains URL selections and resets unsaved controls. Standalone dashboard notebooks use [watch_snapshots](src/constellation_insights/storage/live.py) with a one-minute default. A changed snapshot reruns dependent cells, which may reset their controls. The analysis notebook and exported HTML retain their input snapshot.

To reproduce a result, use `Atlas(snapshot="…")` or launch with `CONSTELLATION_INSIGHTS_SNAPSHOT=<id> uv run --locked constellation-insights serve`. The explicit `constellation-insights ingest` command can restore an older bundled sample over the latest publication. Prefer `pipeline run` or `publish` for regular jobs because they never replace a newer week on the main branch.

### Schedule with Airflow

Use [the Airflow 3 DAGs](dags/constellation.py) and [deployment and backfill instructions](docs/airflow.md). The poll task runs `constellation-insights pipeline run --once --no-publish` every five minutes and skips sources that are not due. Publication reads only the stored data. The examples below describe an alternative local deployment.

For the older refresh, run one task from the checkout with `uv` available and the same absolute `CONSTELLATION_INSIGHTS_STORE` path as the dashboard. The local default is `.local/atlas`. Supply the scheduled interval end in UTC as an environment variable, aligned to a whole hour.

```sh
uv run --locked constellation-insights refresh --end "$INTERVAL_END"
```

For a Python task running in the project environment, call `constellation_insights.publishing.jobs.refresh(end=interval_end)` with an aware datetime. The CLI writes progress to stderr and a JSON result containing `snapshot`, `changed` and `end` to stdout. Failures exit nonzero. Keep the same cutoff on retry. Use a single active run and disable historical catchup because several providers only offer a rolling window. The weekly refresh fetches the full sample, including the orbit feeds. Choose a cadence that respects provider limits. Display checks never contact the science providers.

The local writer uses a POSIX file lock. Run the publisher on the same host as the reader and initialize the repository before scheduling. Distributed workers need shared storage with safe commits or a separate single publisher.

### Extend the tree

- **Derived product** — Add a [versioned algorithm](algorithms/README.md), list the science pages where it belongs and run `constellation-insights derive`. The next refresh also publishes any affected products alongside their inputs.
- **Constellation** — Add a [constellation package](constellations/README.md), list a new satellite's NORAD ID in [sources/celestrak_gp/source.toml](sources/celestrak_gp/source.toml) and validate both. Positions arrive with the next CelesTrak collection, within six hours. The collector, sources panel, models, replay and links read the same definitions.
- **Study** — Add a [phenomenology TOML file](phenomenologies/README.md) and its sample feed. The [generic notebook](notebooks/phenomenology.py) supplies the three default views. Use a dedicated notebook for custom joins or visualizations. Register [related notebooks](constellations/README.md#related-phenomenologies) on the relevant missions. Validate the catalog, ingest the data and restart the server.
- **New provider** — Add `sources/<id>/source.toml`, then an entry in `FEEDS` of [weekly.py](src/constellation_insights/publishing/weekly.py) to bring a column to the pages. Each sample of a batch carries title, agency, source URL, description, variable, unit and records. Each record needs an offset-aware timestamp, a finite numeric value, a label and both coordinates or two nulls. An optional platform name must match the orbit catalog for replay links.
- **Additional analysis** — For another view over an existing dataset, import the shared reader and plots in a new marimo notebook. To publish a new presentation of an existing notebook, add a named Studio view and project its existing outputs.

The offline browser dependencies include [CesiumJS 1.148.1](src/constellation_insights/assets/vendor/cesium.LICENSE), [Three.js 0.187.0](src/constellation_insights/assets/vendor/three.LICENSE), [Leaflet 1.9.4](src/constellation_insights/assets/vendor/leaflet.LICENSE), [Lucide 1.92.0 icons](src/constellation_insights/assets/vendor/lucide.LICENSE), [Inter via Fontsource 5.3.2](src/constellation_insights/assets/vendor/inter.LICENSE), and [Natural Earth boundaries](src/constellation_insights/assets/borders.js). Keep their notices and imagery credits when redistributing.
