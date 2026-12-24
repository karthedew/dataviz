# Compose a notebook application

Start with the [directory layout](../IMPLEMENTATION_PLAN.md#target-shape). An ordinary
contribution needs a Marimo notebook and a menu entry in the root TOML file.
All six phenomenologies live under `notebooks/phenomenologies/`. Each study has
Python helpers beside its notebook that prepare observations, events and models for
its views. Each notebook loads its own observations.

The code is split into two packages, and only one of them loads data:

| Package | Holds |
| --- | --- |
| [`constellation_insights`](../src/constellation_insights/) | UI components, shared state, maps, the application shell and calculations on values you pass in. It opens no store and downloads nothing. |
| [`constellation_data`](../src/constellation_data/) | Collection, publishing, the stores, sample decoders, the snapshot figures in `plots.py` and the Overview reader. |

A notebook imports a reader from `constellation_data`, or uses any other source, and
passes the result to `ci.ui`. The library never imports `constellation_data`, and a test
enforces that.

| Study | Restored exploration |
| --- | --- |
| Weather | Airport temperature reports, freezing filter, linked report details and station history |
| Lightning | Storm selection, flash replay, model comparison and linked energy plots |
| Fire | Thermal detections, selected anomaly details and radiative power distribution |
| Earthquakes | Magnitude and depth, selected events, magnitude filter and narrative Story |
| Space Weather | Forecast, Kp, animated solar disk, flare and sunspot details, solar activity |
| Volcanology | Summit and radius selection, nearby thermal and seismic observations, dated USGS notices |

The studies resolve the shared calendar through `notebooks.shared.window.interval`,
which also supplies the configured default outside the application.
Shared styling, layout and linked selection come from `ci.ui`.
Weather's freezing filter, Earthquake's magnitude filter, and Volcanology's summit
and radius choices persist in the URL across views through `workspace(share=...)`.

## Choose a data source

For **published data**, [connect as a lakehouse reader](airflow.md#connect-from-the-host)
and start `ci app` from this repository. Polaris resolves the Icechunk repository.
Each page load pins the Overview and notebook to the same snapshot or set of
historical snapshots. Presets follow the latest published cutoff. A custom UTC
range can span up to 30 days of retained history. Use `/api/snapshot` to see the
current publication. A missing publication or an unreadable catalog is an error.
Missing observations stay missing.

For the **offline walkthrough**, run from the repository root with Python 3.14.
The sample files provide one fixed week. All counts and dates below refer to it.

```sh
uv run --locked constellation-insights app --check
CONSTELLATION_INSIGHTS_STORAGE=local uv run --locked constellation-insights app
```

Open [the globe](http://127.0.0.1:8766/). Explore satellites and ground stations in
**Bodies** or switch to **2D Map**. In the toolbar calendar, choose **Last 6 hours**
and **Apply time range**. The Overview then shows 248 flashes and 72 fire detections.
Open **Phenomenologies → Fire** for the same 72 detections. **Lightning** says
`No coverage in this time range`, because its study hour is 15 Dec 2026 07:00–08:00 UTC.
Click a satellite on the globe to inspect its mission, instruments and orbit, then follow
**State of Health** to its grid.

A notebook fills the area below the toolbar. Click the application title to return to the
globe. It comes back with the camera, layers and replay cursor you left. Copy the URL to
share a notebook, its view, its declared choices and its shared selections. The calendar
bounds the replay and the notebook data. The replay cursor and the length of the trail
drawn behind it stay local to each Earth view.

To verify a custom selection, choose December 11, 2026 and set **From** to 10:01
and **To** to 16:02 UTC. Apply the range. The Overview shows 187 flashes and 159 fire
detections, and Fire shows the same 159. The calendar also offers 6 hours, 24 hours,
3 days and 7 days ending at the sample cutoff.

## Develop a notebook

From a feature branch, pick a short ID such as `aurora` and run one command.

```sh
uv run ci dev aurora
```

The first run creates `notebooks/phenomenologies/aurora/notebook.py` with a Studio view in
`views/observations/`, then opens the local Marimo editor. The editor uses the project
environment, so the CI package is already available. Running the same command again opens
your work without replacing it. You can also use a registered ID such as `lightning` or a
project-relative path such as `notebooks/quality.py`. A path creates an ordinary notebook
without Studio views. Click **Run** if your Marimo settings do not run a notebook when it opens.

The editor gets the project root first on `PYTHONPATH`, as the application does. Import a
module beside your notebook by its project path, such as
`from notebooks.phenomenologies.aurora import filters`. A bare `import filters` could load
another study's `filters.py` in the shared application process, so `ci check` rejects it.

The starter has three cells. The first imports `constellation_insights` and displays
`controls = ci.ui.controls()` in the editor. The next reads `state = ci.state(controls)`.
Existing notebooks can call `ci.state()` alone for the configured defaults in development.
Changing a dropdown reruns cells that read `ci.state(controls)`. Select **Custom** to
use the UTC start and end fields in the editor. Replace the last cell, `observations_view`,
with your analysis. In the hosted app, the shell draws the controls and the same code reads
the shared URL state. No editor-only code needs removing before review.

For a study that uses the Overview data, resolve the range and read the selected
publication in the notebook's own helper. For example, Weather can use the same
observations as the globe.

```python
from notebooks.shared import publication, window

start, end = window.interval(ci.state(controls))
reader = publication.selected(start, end)
if reader is not None:
    reports = reader.study("weather").to_dataframe()
```

The [shared reader](../notebooks/shared/publication.py) returns `None` in local
mode, where the study can choose its own examples. Use `publication.atlas()` when
the full pinned week matters, for example to retain storm membership or look up a
sunspot report outside the selected interval. A selection across several weeks
returns the combined history within the requested bounds. Keep the interpretation
of these products in the study helper.

To see the draft inside the full menu, use a second terminal.

```sh
uv run ci dev aurora --preview
```

Open the [local draft preview](http://127.0.0.1:8767/). The draft opens directly in the
same shell. Your checked-in menu stays unchanged. Save in Marimo and restart the preview
to pick up edits. Use `--port` for another port. Both author modes bind to loopback.
Marimo protects the editor with a local token. Keep its URL private. Only edit trusted
notebooks because their cells execute as your local user.

A State of Health notebook works the same way. `ci dev notebooks/soh/goes_19/notebook.py`
opens it for GOES-19, the one satellite that uses the file. If several satellites share a
file, add `--satellite <NORAD ID>`. With `--preview`, `/` opens `/soh/60133/`. See
[State of Health notebooks](../notebooks/soh/README.md).

## Submit a notebook for review

```sh
uv run ci register aurora --title "Aurora"
uv run ci check
```

Registration appends a page to the local TOML file. It never commits, pushes, merges
or deploys. You can also write the entry by hand. A State of Health notebook needs no
entry, and `ci register` refuses one. The check lists the pages, their views and the
satellite pages. It checks project-qualified imports and compiles ordinary Python
helpers, including nested helper packages, without executing them. Strict Marimo
checks run on notebook entrypoints only. Syntax errors in helpers fail the check.

Include the notebook, `constellation-insights.toml` and any supporting files in one
change for review against the protected branch. Include the steps to reproduce the view and explain
the source, time range and any data that visitors will see. Leave credentials and
personal data out of the change.

Run `uv run --locked ci check` locally and include the result with the change.
Maintainers review the Python, its inputs and the effects of running it for anonymous
visitors before merging. After the move to GitLab, merge request pipelines can automate
the checks. No CI service is required today.

Run `uv run --locked ci app` from the reviewed revision. The menu comes exclusively
from that revision's `[[app.pages]]` entries. The endpoint requires no login. It defaults to
localhost. A deployment can set `--host 0.0.0.0` for network access. Serve only run mode
and keep the editor local. Publishing the merged
revision is a separate deployment step.

## Register a notebook

The [application declaration](../constellation-insights.toml) controls the page order.
This checkout uses `shell = "atlas"` under `[app]`. It reserves `/p/overview/` for
the globe and uses the registered pages for the toolbar directory. Add
`toolbar_icon = "satellite"` to a page entry to give it a direct shortcut beside the
directory. Use an icon from the [bundled set](../src/constellation_insights/assets/vendor/icons.json).
The server caches up to five rendered globe intervals, keyed by the publication
selection and UTC range. It renders each browser's choices separately.
The offline globe loads the repository's sample catalog in memory.
The globe uses the [shared place
index](../scripts/geography/README.md) and can serve [seasonal basemaps](../scripts/imagery/NASA.md)
and [regional imagery](../src/constellation_insights/assets/tiles.md#offline-regional-imagery).
Notebook authors can use any data source.

| Key | Meaning |
| --- | --- |
| `[app] title` | Name in the toolbar and the browser tab |
| `[app] shell` | `"atlas"` opens on the globe at `/p/overview/`. `"plain"`, the default, opens on the first page. |
| `[app] overview` | Atlas shell only, and needed to serve it. The Python module that loads the globe's data. This repository uses `constellation_data.overview`. |
| `[app] constellations` | Optional. [Constellation folders](../constellations/README.md#show-a-package-in-ci-app) whose satellites appear in Bodies and at `/soh/<NORAD ID>/`, in group order. |
| `[app.atlas] layers` | Optional, atlas shell only. [Products](../phenomenologies/README.md#products-on-the-overview) on the Overview, in drawing order, each with `product` and `visible`. Omit it for the weekly layers. `layers = []` keeps only tracks and Bodies. |
| `[[app.pages]]` | `id`, `title`, `notebook` and optional `toolbar_icon`. Only these entries fill the menu. |
| `[app.state.<key>]` | A shared choice. See [how anonymous preferences work](#how-anonymous-preferences-work). |

```toml
[app]
title = "Constellation Insights"
shell = "atlas"
overview = "constellation_data.overview"
constellations = ["goes-r", "jpss", "eos", "landsat", "gpm", "sdo"]

[app.atlas]
layers = [
    { product = "lightning.flashes", visible = true },
    { product = "lightning.storm_cells", visible = false },
    { product = "fire.detections", visible = true },
]
```

Visitors can switch any listed layer on or off. Listing a layer never runs a model and
does not change the menu or the collection. A layer without coverage in the UTC range
says `No coverage in this time range`, and the others stay usable. The page ID `overview`
is reserved in the atlas shell. With `constellations`, the page ID `soh` and the state key
`satellite` are reserved too. `constellations` also works with `shell = "plain"`. The loader
reports every problem at once, one per line, as `<file>: <location>: <message>`, for example
`<folder>/constellation-insights.toml: app.atlas.layers[1].product: unknown product 'lightning.storm_cell', did you mean 'lightning.storm_cells'?`.

Omit `shell` or choose `"plain"` for a standalone project. The first registered
notebook is then home. It needs only the installed package, its own Marimo files and a
TOML file like this one.

```toml
[app]
title = "Mission desk"

[[app.pages]]
id = "overview"
title = "Overview"
notebook = "overview.py"

[[app.pages]]
id = "health"
title = "State of health"
notebook = "health.py"

[app.state.window]
kind = "time_range"
start = 2026-12-09T04:00:00Z
end = 2026-12-16T04:00:00Z
label = "Time window"
options = ["6h", "24h", "3d", "7d"]
default = "24h"
persist = true
```

Run `constellation-insights app path/to/constellation-insights.toml` or use
`ci.app(path)` as the ASGI application. The loader resolves notebook paths relative to the
file. Use trusted notebooks since Marimo executes their Python. The `--check` option
validates the declaration and lists the routes without executing cells. Restart after edits.
Each notebook remains editable on its own with `marimo edit`.

This checkout sets `theme = "dark"` under `[tool.marimo.display]` in
[`pyproject.toml`](../pyproject.toml) so Marimo's native controls match the globe
in both the editor and the running app. Use the same setting in a standalone project.

## Routes

Both shells serve the same addresses. The atlas shell adds the globe and the imagery routes.

| Address | Page |
| --- | --- |
| `/` | Redirects to the home page, with the resolved choices |
| `/p/<page>/` | A notebook, with its default view |
| `/p/<page>/<view>/` | Another [Studio view](#studio-views). The default view's own name redirects to `/p/<page>/`. |
| `/soh/<NORAD ID>/` | The State of Health notebook of one satellite, below a common header |
| `<page address>preferences/<key>/` | `POST` saves one persistent choice, then returns to the same page |
| `/notebooks/...` | The Marimo and Studio applications inside the frames. Open the addresses above instead. |

Unknown addresses answer 404 with `Unknown notebook`, `Unknown view`, `Unknown satellite`
or `No State of Health notebook is configured for <name>`. No part of an address is
used as a file path. `uv run ci app --check` prints every route.

## Build a page in Python

Create controls in one Marimo cell. In the hosted app this leaves the controls to
the toolbar. In `ci dev` it displays the same choices as native Marimo widgets.

```python
import constellation_insights as ci

controls = ci.ui.controls()
controls
```

Read them in a second cell. Existing hosted notebooks can use `ci.state()` directly.

```python
state = ci.state(controls)
```

In a third cell, pass your own columns or a data frame to the same components used
by declared pages. These four values are a fixed illustration. In a real notebook
use the interval in `state` when fetching or filtering measurements.

```python
samples = {"power": [1, 2, 3, 5]}
peak = ci.ui.metric(
    samples, id="peak", label="Peak", stat="max", field="power", unit="W"
)
chart = ci.ui.hist(samples, id="power", title="Power (W)", x="power", bin=2)
ci.ui.dashboard(
    "State of health",
    chart,
    metrics={peak.label: peak},
    status="Example telemetry",
)
```

`ci.ui.metric` shows `Unavailable` when it has no finite value.

For the repository's sample reader, the following cell applies either form of
shared state to a declared page, including its metrics and histogram.

```python
from constellation_data.fixtures import sample

page = ci.page("lightning", read=sample, state=state)
page.show()
```

For an independent experiment, create a local picker with
`picker = ci.ui.time_range(start="2026-12-09T04:00Z", end="2026-12-16T04:00Z")`.
Display `picker` in that cell and call `ci.state(picker)` downstream. This control
does not write the host's preferences.

The [standalone fleet example](../notebooks/fleet.py) demonstrates a dropdown and
instrument list. It is unregistered, so it stays out of the application.
Ordinary Marimo notebooks can join the app without using the dashboard helper.
The UI library owns the shared styles. The notebook owns the values and can use any data
engine. Neither the app declaration nor the dashboard needs a dataset schema.

## Layouts and workspaces

A notebook chooses the layout below the toolbar. `ci.ui.workspace` can place any named
outputs in a grid template, including full-width content before or between scenes and
plots. It also retains the simpler `left`, `main`, `right` and `grid` arrangement below.
`ci.ui.grid` stacks rows, and each `ci.ui.row` holds one, two or three outputs in columns
that are equal by default. Pass anything Marimo can display: a figure, a `mo.ui.table`,
a form, a stack, tabs, text or a CI component. A native widget keeps its value.

```python
observations_view = ci.ui.workspace(
    areas={
        "forecast": forecast,
        "main": solar_disk,
        "right": selected_region,
        "flux": xray_plot,
    },
    template=[
        "forecast forecast",
        "main right",
        "flux flux",
    ],
    columns=(3, 1),
    share={"region": selected_region_id},
)
```

Each template string is a row of space-separated area names. Repeating a name spans
columns or rows; every area must form one rectangle and appear in the template. A `.`
leaves an empty cell. `columns` sets positive relative widths, so `(3, 1)` gives the
first column three quarters of the available width. Columns are equal if omitted.
Without a template, areas stack in mapping order. On narrow screens, named areas stack
in their first appearance in the template, which is also their keyboard reading order.
Area names describe the notebook's content rather than a fixed navigation or scene role.

Use either `areas` with its optional `template` and `columns`, or the original region
arguments. A named area may itself contain a `ci.ui.grid` or another workspace. Both
forms preserve the same shared selections and render only one outer runtime and host
connection.

Wrap an output in `ci.ui.region` to choose its presentation explicitly:

```python
solar_scene = ci.ui.region(
    solar_disk, framed=False, min_height=880, compact_min_height=620
)
forecast_row = ci.ui.region(forecast, framed=False)
plots = ci.ui.region(ci.ui.grid(ci.ui.row(xray_plot)), framed=False)
```

Regions normally have a card background, border and padding. `framed=False` removes
that surrounding card, letting the workspace or study background show through.
`min_height` reserves a positive whole number of CSS pixels; content can still grow
taller. Optional `compact_min_height` replaces that minimum when the workspace is at
most 760 pixels wide. It also takes positive whole pixels and requires `min_height`.
Without it, `min_height` applies at every width. A grid row's own height remains a
minimum for its cells. The same wrapper works in named areas, `left`/`main`/`right`,
and grid cells.
It retains the original widget and selection state. Nested grids can opt out of an
outer card while their individual cells keep their own frames.

```python
import marimo as mo

import constellation_insights as ci

unit = mo.ui.dropdown(["W", "kW"], value="W", label="Unit")
samples = {"power": [1, 2, 3, 5]}
observations_view = ci.ui.workspace(
    left=unit,
    main=ci.ui.hist(samples, id="power", title="Power", x="power", bin=2),
    right=mo.md("Notes"),
    grid=ci.ui.grid(
        ci.ui.row(mo.md("One output fills the row"), height=120),
        ci.ui.row(mo.md("Wide plot"), mo.md("Narrow notes"), columns=(3, 1)),
        ci.ui.row(mo.md("Three"), mo.md("equal"), mo.md("columns"), height=360),
    ),
)
observations_view
```

- `left`, `main` and `right` are each optional. The main region takes the remaining width.
  Without any of them the grid starts directly below the toolbar. A State of Health
  notebook uses a grid alone.
- Rows are 240 CSS pixels high by default. `height=` sets a positive whole number. Rows
  grow when their content needs more room. Charts with markers need at least 160 pixels.
- Each row can set `columns=(3, 1)` or other finite positive relative widths, with one
  weight per output. This uses the same proportions as workspace columns. Defaults
  remain equal, and nested rows choose their own widths independently.
- Below 760 pixels of width the cells stack in reading order.
- The outermost layout brings its styles and script once. Nested layouts bring neither.
  The workspace also displays in the editor without the application.

Mistakes name the row, such as `Grid row 2 has 4 outputs (str, _md, int, list). Use one
to three outputs in each ci.ui.row().` or `Grid row 1, output 2 is None. Return the output
from its cell or remove it.`

For the Phenomenologies presentation, wrap that layout in `ci.ui.study`:

```python
observations_view = ci.ui.study(
    "Fire & Thermal Anomalies",
    ci.ui.workspace(main=fire_map, right=summary, grid=plots),
    subtitle="Radiative power across sampled detections",
    source="Offline sample",
    accent="#ff985d",
    icon="flame",
)
```

The frame supplies the study heading, bundled galaxy background, page spacing and panel styling in both
Studio and the editor. Choose an optional [bundled icon](../src/constellation_insights/assets/vendor/icons.json)
to match the menu, or omit it for the orbit emblem. A main scene beside a compact right rail follows the original
science dashboard proportions. Set `wide_sidebar=True` for a table beside the map, as in
Lightning Observations. Both layouts stack on narrow screens. The frame preserves the enclosed
workspace's controls, selections and host connection. Generic workspaces and State of
Health grids keep their own styling. Fire composes its existing `page.show()` metrics
and histogram with an Earth view of the same selected detections; the optional science
preview still uses the manifest renderer.
The sky uses one shared host asset or Marimo session file, and embeds its bytes in a
standalone export. An unframed solar scene uses the same continuous background.

For a composition that places the heading elsewhere, `ci.ui.title("Space weather",
subtitle="Solar activity", source="NOAA SWPC", eyebrow="Phenomenology")` is also
available as a standalone output. Put it in any named workspace area. Its text is
escaped and it owns no selection state, navigation or data reads.

## Panels, metrics and shared values

These pieces take finished values and any Marimo output. None of them reads data: load
it in the notebook or a module beside it, then pass the result in.

```python
import marimo as mo

import constellation_insights as ci

threshold = ci.ui.value(5)  # its own cell
```

```python
slider = threshold.bind(mo.ui.slider, 1, 10, label="Threshold")
```

```python
box = threshold.bind(mo.ui.number, 1, 10, label="Exact")
```

```python
kept = [v for v in (2, 4, 6, 8) if v >= threshold.value]
ci.ui.study(
    "Example",
    ci.ui.workspace(
        main=ci.ui.panel(
            "Values",
            ci.ui.bars([str(v) for v in kept], kept, unit="W"),
            actions=[slider, box],
        ),
        right=ci.ui.metrics(("Kept", len(kept), "of 4")),
    ),
)
```

| Function | What it does |
| --- | --- |
| `ci.ui.value(initial)` | State that cells share. Read `.value`, change it with `.set(new)`, or build a control with `.bind(control, *args, **options)`. Controls bound to one value follow each other. |
| `ci.ui.metrics(*items, columns=3)` | Headline numbers from `ci.ui.metric(...)`, `(label, value)` or `(label, value, note)`. |
| `ci.ui.bars(labels, values, *, title="", unit="", note="", colors=None, format="{:,}", keys=None)` | Horizontal bars. `keys=` names each row's record for `ci.ui.link`. Pass a mapping of names to sequences to compare several series on one scale. |
| `ci.ui.panel(title, output, *, actions=(), note="", collapsed=None)` | An output under a heading with controls. `collapsed=True` or `False` makes it foldable. |

- Give each `ci.ui.value` its own variable in its own cell. Marimo reruns the cells that
  name that variable, so separate values rerun only what depends on them. One held inside
  a dictionary or an object reruns nothing.
- Use a value for a filter, model or threshold. Use a
  [selection](#selections-and-linked-components) for one record that charts and maps
  highlight. `ci.ui.link(control, selection=...)` lets a dropdown or other control whose
  value is a record's key drive a selection.
- `ci.ui.study` and `ci.ui.title` take Marimo outputs as text parts, and `controls=[...]`
  shows controls in the heading.

## Selections and linked components

A selection is one record that several outputs show and change together. Declare it with
the records and a column of stable IDs. Bind its `ui` in a cell of its own, and read the
committed ID in another cell. Only the cells that read it rerun.

```python
import marimo as mo
import pandas as pd

import constellation_insights as ci

flares = pd.DataFrame(
    {
        "id": ["f1", "f2", "f3"],
        "peak": pd.to_datetime(
            ["2026-12-11T10:05Z", "2026-12-11T12:40Z", "2026-12-11T12:40Z"]
        ),
        "class": ["C1.2", "M2.0", "C4.1"],
        "lat": [12.0, -20.0, None],
        "lon": [30.0, -45.0, None],
    }
)
flux = pd.DataFrame(
    {
        "time": pd.date_range("2026-12-11T10:00Z", periods=24, freq="15min"),
        "value": [float(n % 7) for n in range(24)],
    }
)
flare = ci.ui.selection("flare", source=flares, key="id", version="catalog-1")
span = ci.ui.interval("span")
```

```python
chosen = flare.ui  # its own cell
applied = span.ui
```

```python
observations_view = ci.ui.workspace(
    main=ci.ui.solar_disk(flares, selection=flare),
    right=ci.ui.table(flares, selection=flare, filter=span, time="peak"),
    grid=ci.ui.grid(
        ci.ui.row(
            ci.ui.time_series(
                flux, label="X-ray flux", marker=flare.field("peak"), brush=span
            ),
            height=200,
        ),
        ci.ui.row(ci.ui.details(flares, selection=flare)),
    ),
)
observations_view
```

```python
answer = mo.md(f"Selected flare: {chosen.value}, {chosen.status}")
ci.ui.result(answer, selection=chosen)
```

| Function | What it does |
| --- | --- |
| `ci.ui.selection(name, *, source, key, version=None, requested=None)` | Declares the choice. `.ui.value` is the record's ID or None. `.ui.status` is `empty`, `selected` or `unavailable`. `.ui.revision` counts changes in this tab. `requested=` gives the first ID in place of `sel.<name>` from the address, and skips the address's version check. |
| `ci.ui.interval(name)` | Declares a time filter. `.ui.value` is None or a `(start, end)` pair of UTC datetimes. |
| `ci.ui.table(data, *, selection, columns=None, filter=None, time=None, page_size=100)` | Rows that select. Previous and Next page through them, and the page with the selected row opens. Set `page_size=None` for one scrollable list without paging buttons. With `filter=` and `time=`, an applied filter hides rows outside it and says how many remain. |
| `ci.ui.details(data, *, selection, columns=None, title=None, subtitle=None, summary=None, secondary=(), layout="default")` | The fields of the selected record. Optional `title`, `subtitle` and `summary` name text columns for a summary card; `columns` lists visible facts and `secondary` places source fields under Report details. `layout="compact"` uses a small heading, an inline summary, and a two-column fact grid. Without presentation options, every field is shown by default, including the key. All values are escaped text. |
| `ci.ui.solar_disk(data, *, selection, lat="lat", lon="lon")` | Pins on the Sun. Records without a position stay selectable elsewhere, and the disk counts them. |
| `ci.ui.time_series(data, *, time="time", value="value", label="", unit="", marker=None, brush=None, tolerance=None, colors=None)` | Measurements over UTC time. `value=` is a column, a list of columns or a mapping of columns to legend names. They share one time column, unit and scale, and a missing value breaks its own line. `colors=` is a hex color or one for each column. `marker=` puts a selection's records on the chart. `brush=` lets a scientist apply an interval. `tolerance="5min"` reads the nearest sample within that time and breaks the line across longer gaps. |
| `ci.ui.link(output, *, selection, layer=None)` | Links an output that CI did not build. See below. |
| `ci.ui.result(output, *, selection)` | Marks an output that Python computed for a selection. It shows `Updating` while it answers an older choice. Pass the bound control, `selection=chosen`. |

Space Weather also composes its original scientific report views directly into named
areas: `ci.ui.space_weather_forecast(kp, forecast)` draws seven daily cards,
`ci.ui.planetary_kp(kp)` compares measurements and the two forecast products, and
`ci.ui.solar_activity(events, wind)` draws the class, daily activity, wind/Bz and
cumulative flare plots. These reuse the original chart renderers inside the shared
workspace runtime; they do not embed the old dashboard or create another application.
The Kp model comes from `solar.kp_model`. A live selection ending at a weekly
publication cutoff can show its issued forecasts. Earlier cutoffs and multiweek
history show only completed three-hour Kp measurements in the selection. The
offline example keeps the same issued forecasts as the observation range changes.
Activity events carry actual catalog coverage.
Wind and Bz use independent UTC bins with missing values preserved as gaps. Each
report's controls are scoped to its own component, so several reports can coexist.

- Selecting a record highlights it in every linked output and moves the time cursor to it.
  Selecting it again clears it. Equal times stay separate markers. A click on a chart
  away from a marker moves the cursor only. Identity never comes from a time.
- Brushing previews a span on every linked chart. **Filter** applies it to the outputs
  that name the interval. **Clear filter** removes it. **Use as application time range**
  sets the toolbar range. It appears only inside the application.
- Rows and pins work with Tab and Enter.
- `ci.ui.link` on a native `mo.ui.table` publishes its selected row but cannot show a
  selection made elsewhere. Call it outside the cell that builds the table. On an
  [Earth view](#earth-views) it publishes and receives. Link it again for a second
  selection, and pass `layer=` when two layers use the same key.
- An interactive chart from a plotting library links the same way as a native table when
  it is a Marimo control whose value is the selected rows and they include the key column.
- Your own HTML or SVG publishes and highlights. See [Link your own chart](#link-your-own-chart).
- Each selection name is used once in a notebook. Names use lowercase letters, digits and
  underscores. An ID or a version has at most 200 characters.

### Link your own chart

Put `selection.mark(key)` on the element that stands for a record, then pass the chart to
`ci.ui.link`. A click or Enter selects the record everywhere, and a selection made
elsewhere highlights the element. No JavaScript is needed.

```python
import marimo as mo

import constellation_insights as ci

passes = [{"id": "p1", "x": 20, "y": 30}, {"id": "p2", "x": 70, "y": 12}]
orbit_pass = ci.ui.selection("orbit_pass", source=passes, key="id")
dots = "".join(
    f'<circle {orbit_pass.mark(p["id"])} cx="{p["x"]}" cy="{p["y"]}" r="4" fill="#7fb4ff"/>'
    for p in passes
)
sketch = mo.Html(f'<svg viewBox="0 0 100 45" width="100%">{dots}</svg>')
ci.ui.workspace(
    main=ci.ui.link(sketch, selection=orbit_pass),
    right=ci.ui.table(passes, selection=orbit_pass),
)
```

The selected element has `aria-pressed="true"`, so your own CSS can style it. Bars link
the same way: `ci.ui.link(ci.ui.bars(labels, values, keys=ids), selection=...)`.

## Shared choices and views

The page address carries each selection as `sel.<name>` and its version as
`sel.<name>.v`. Refresh, Back, a copied link and another view of the same study restore it.
A link to a record that the data no longer has says, for example,
`flare f9 isn't available in this data.` and selects nothing. So does a link whose version
differs. Use a version, such as a hash of the data, whenever an ID could mean another
record in other data.

A notebook can share other choices too. `ci.ui.shared` gives the starting value from the
address, and `share=` on the outermost workspace writes the current value back.

```python
model = mo.ui.dropdown(
    ["baseline", "compact"],
    value=ci.ui.shared("model", "baseline", ["baseline", "compact"]),
    label="Model",
)
```

```python
models_view = ci.ui.workspace(
    main=mo.vstack(
        [
            model,
            ci.ui.open_view(
                "observations",
                label="Use in Observations",
                values={"model": (model.value, "run-1"), "storm": None},
            ),
        ]
    ),
    share={"model": (model.value, "run-1")},
)
models_view
```

- `ci.ui.shared(name, default, options=None)` has no version. A value outside `options`
  gives the default.
- In `share=`, a value is text, None to clear it, or `(text, version)`. When a link carries
  the same text with another version, the workspace says
  `The model or data has changed since this link was made.` and keeps the current result.
- `ci.ui.open_view(view, *, label, values=None)` is a button that opens another view of the
  study with those values. None clears a value. The button appears only inside the
  application.
- The address keeps at most eight shared names, each value 1 to 200 characters. Shared
  values never appear in `ci.state()` and are never saved as preferences.
- Links to another study, a satellite or home carry no shared values.
- After a change of time range the notebook reloads. Choices that the new range lacks
  are cleared without a message. Only a link to a missing record says it is unavailable.

## Earth views

`ci.ui.atlas` shows a notebook's own layers on a 3D globe or a 2D map. It needs no
store, weekly reader, Overview page or toolbar, and it runs in the editor too. Place
search, the pin and city labels work as on the Overview.

```python
import pandas as pd

import constellation_insights as ci

flashes = pd.DataFrame(
    {
        "flash_id": [1, 2, 3, 4],
        "time": pd.to_datetime(
            [
                "2026-12-15T07:01Z",
                "2026-12-15T07:03Z",
                "2026-12-15T07:04Z",
                "2026-12-15T07:09Z",
            ]
        ),
        "lat": [-17.3, -17.5, -17.1, -17.6],
        "lon": [-66.1, -65.8, -65.9, -66.3],
        "energy": [12.0, 40.5, 8.2, 77.0],
    }
)
cells = pd.DataFrame(
    {
        "id": ["cell-1"],
        "outline": [ci.ui.hull(flashes.lat, flashes.lon)],
        "start": [flashes.time.min()],
        "end": [flashes.time.max()],
    }
)
flash_map = ci.ui.atlas(
    "tiles",
    [
        ci.ui.points(flashes, id="flashes", title="Flashes", value="energy",
                     unit="fJ", key="flash_id", symbol="bolt"),
        ci.ui.outlines(cells, id="cells", title="Cells", key="id"),
    ],
    id="storm",
    trail_hours=1,
)  # fmt: skip
flash = ci.ui.selection("flash", source=flashes, key="flash_id")
```

```python
ci.ui.link(flash_map, selection=flash)
```

- `ci.ui.atlas(view="globe", layers=(), *, id="atlas", center=None, zoom=None, window=None,
  time=None, trail_hours=6, height=520, focus=None, speed=None)`. `view` is `"globe"` or `"tiles"`. `center` is a
  city name, `(lat, lon)` or a `ci.places.Place`. Without one, the view shows every record.
  `trail_hours` is 1, 3, 6, 12 or 24.
- `ci.ui.map(center, layers=(), **options)` is a 2D view at `center`.
- `ci.ui.points(data, *, id, title, ...)` draws observations at one place and time each.
  `ci.ui.outlines(data, *, id, title, ...)` draws areas that last from `start` to `end`.
  `key=` names the column a selection uses. `coverage=` lists the observed spans, so a time
  without data differs from a time without events.
- `ci.ui.hull(lat, lon)` gives the outline around a group of points, also across the
  antimeridian.
- A view keeps its camera, time and visible layers under its `id` through reruns, and
  replay never starts by itself. Two Earth views in one notebook need different `id`s.
- `focus=` names the displayed subject. A changed key fits its content and starts at
  the authored cursor, then retains later camera moves. This lets a cluster selection
  replace a whole-study replay without restoring the whole-study camera. `speed=` is
  simulated seconds per real second; for example, `speed=60` plays an hour in one minute.
- `ci.ui.link(..., focus=True)` moves an Earth view closer when a new point is selected.
  Restoring an existing selection leaves the camera alone.
- `#space[data-settled="true"]` marks a view that has finished drawing. Browser checks wait for it.

**Opening a study from the Overview.** Pause the globe somewhere and open a study. The
Overview is kept in this tab. Each Earth view of the study starts once at the Overview's
place and time, with its own projection and layers. Panning, playing or changing models
there leaves the Overview alone. Back, refresh, a rerun and a change of view keep the
study's own camera. Going from one study straight to another starts nothing new. Return
with the application title: the globe, its layers and its cursor are as you left them.
An address with `sat`, `body`, `lat`, `t` or `now` wins over the saved Overview. A notebook
opened directly loads no globe script.

**A radius around a place.** The camera never changes a selection. To select by distance,
do it in Python and keep the observation IDs and the resolved place with the result.

```python
from pathlib import Path

import constellation_insights as ci
from notebooks.phenomenologies.lightning import models

flashes = models.load(Path(".")).flashes
place = ci.places.search("Cochabamba")
nearby = ci.places.within(flashes, place, radius_km=100)
saved = {
    "place": place.label,
    "geonames_id": place.id,
    "lat": place.lat,
    "lon": place.lon,
    "radius_km": 100,
    "flash_ids": nearby.flash_id.values.tolist(),
}
```

`within` keeps the source order and IDs and adds `distance_km`. With the bundled study
hour, 1,012 flashes lie within 100 km of Cochabamba.

## State of Health notebooks

A satellite's `soh_notebook` in its [constellation package](../constellations/README.md#state-of-health-and-calibration)
names a notebook under `notebooks/soh/<name>/notebook.py`. `ci app` serves it at
`/soh/<NORAD ID>/`. The host draws a common header with the name, constellation, agency,
NORAD ID and instruments. The notebook contributes only a grid named `health_view` and
reads its satellite with `ci.satellite()`. It has no Studio views and no view selector, and
it loads no Earth view. See [State of Health notebooks](../notebooks/soh/README.md).

## Studio views

A study can have several named views of one notebook, as native
[Marimo Studio](../notebooks/studio/README.md) projects. The notebook's script header names
them. `ci dev <id>` writes this header.

```python
# /// script
# requires-python = ">=3.14,<3.15"
#
# [tool.marimo-studio]
# default = "observations"
# view_root = "views"
#
# [tool.marimo.display]
# theme = "dark"
# ///
```

The theme colours Marimo's own controls to match the dark views. Each folder under
`views/` is one view, with a `view.toml` and an `index.html` that binds
notebook outputs, such as `<marimo-output value="observations_view"></marimo-output>`.
The default view is at `/p/<page>/` and the others at `/p/<page>/<view>/`. The toolbar
shows a view selector only for two or more views. The order is the default view, then the
others by name. A view change keeps the UTC range and the shared selections.

The application mounts each Studio notebook at `/notebooks/<page>/` and starts and stops it
with the server. Studio writes locks and build files beside the views, so a read-only
`views` folder gives HTTP 500.

## How anonymous preferences work

The application resolves each choice in this order.

1. An explicit URL value selects the view for this tab. Unknown values are rejected.
2. With `persist = true`, a valid preference from this browser supplies a missing value.
3. The TOML default fills in any remaining choices. Omit `persist` for session-only choices.

Choosing a persistent option saves its public value in an HTTP-only cookie for 30 days.
Opening a shared URL does not change the saved preference. Clearing cookies resets it.
Two people sharing a browser profile also share preferences. Independent browser profiles
and devices have separate defaults. Already open tabs keep their own URLs.

The `time_range` control supports two mutually exclusive forms of `ci.state()`.

| Selection | Notebook values | Meaning |
| --- | --- | --- |
| Preset | `{"window": "6h"}` | Last six hours ending at the publication cutoff or the fixed sample cutoff in `data/preview.toml`. Hosted live notebooks receive the resolved UTC bounds. |
| Custom | `{"from": "2026-12-11T10:01Z", "to": "2026-12-11T16:02Z"}` | Include the start and exclude the end. Both timestamps are UTC and precise to a minute. |

The app rejects missing endpoints, reversed intervals, mixed preset and custom values,
and selections outside the declared bounds. With persistence enabled, Apply stores both
endpoints in one cookie. An expired interval falls back to the configured default.
For a simple list of choices omit `kind`, `start` and `end`.

| Action | What changes |
| --- | --- |
| Open the app | The shell validates the URL, then applies browser preferences and configured defaults. |
| Pick an option | The shell changes that key, preserves the others and opens a new URL. |
| Open a notebook | Navigation changes the route and carries all declared choices. |
| Read `ci.state()` | The active notebook receives an immutable mapping of strings. On a State of Health page it also holds `satellite`. Standalone notebooks can supply their own defaults. |
| Refresh, share or go Back | The URL reconstructs the selection. A link restores the same data only when the notebook reads a fixed version. |

The [loader and state transitions](../src/constellation_insights/config/application.py) use only
the standard library. Uvicorn serves the [Starlette application](../src/constellation_insights/server/application.py).
Starlette handles page routes and preference updates. It mounts Marimo's ASGI app
with a path for each registered notebook and passes choices into the active frame
as prefixed query parameters. The wrapper keeps Marimo routing separate from the app URL.

A calendar change reloads the page and the active notebook, and local controls may
reset. A shared selection changes only the address, without a reload. Keep the state small and public,
such as a window, platform or model ID. Keep credentials, datasets and mutable Python
objects out of URLs. Independent tabs and users never share a global Python dictionary.
Live synchronization between users is outside this implementation.

## Messages and trust

Notebooks are trusted code. Their Python runs on the server with the server's rights,
and their pages run in the visitor's browser. Review a notebook as you would review any
other code before you register it.

A notebook and the application talk only through window messages of the form
`{v: 1, type, ...}`: `ci.host.hello`, `ci.time.request`, `ci.share`, `ci.view.open` and
`ci.atlas.open` or `ci.atlas.save` from the notebook, and `ci.host.ready`, `ci.time.result`
and `ci.atlas.state` from the application. Each page load has a fresh random token in the
frame address, as `_ci_host`. The application ignores a message without that token, from
outside the active frame, from another origin, or with wrong field types or sizes. It
accepts `sel.<name>` only for names the workspace declared. The token never appears in the
outer URL, in `ci.state()` or in our log lines. A notebook accepts replies only from the
application's window.

## Known limits

- Automatic Earth-view bounds use map zoom levels for both renderers. A worldwide
  layer can open as a distant, small globe. Set an explicit `center` without `zoom`
  for the globe's fitted camera, as Fire does. Renderer-specific automatic framing
  remains a follow-up.
- Not tested: Firefox, Safari, mobile devices, a real GPU, static export, a reverse proxy,
  several server workers and screen readers.
- CI components cannot be drawn inside `mo.lazy`.
- Outside the application shell, a Studio view cannot remember its Earth view's camera,
  because its origin is opaque. The notebook editor can.
- In Studio views, Marimo can apply two quick changes of a native widget, such as a slider,
  in the wrong order. This is upstream behaviour.
- State of Health reads recorded telemetry from the publication's `operations`
  group when available. The offline example lacks `data/operations.json` and
  displays modelled tracks only. Suomi NPP has no track in the example.
- The project asks Marimo to run a notebook when it opens. If your own Marimo configuration
  sets `auto_instantiate = false`, the editor that `ci dev` opens waits for a click on **Run**.
- The application relies on Marimo internals: the text input's shadow root, the session
  manager, the virtual file registry and request metadata. The versions are locked, and a
  test guards each.
- Marimo can log harmless messages from `Lifespans._manager` at shutdown.

## Verify the package outside this repository

```sh
uv build --wheel --out-dir .local/composition-wheel
uv run --locked python scripts/check_notebook_wheel.py .local/composition-wheel/*.whl
```

The smoke check installs the wheel in a temporary directory and uses the locked dependencies.
It builds a plain project with one notebook and one TOML file, checks the dashboard,
calendar and place search, then opens a separate science project with the constellation
packages, the Overview layers and the Fire notebook. It also creates a draft with `ci dev`.
The distribution still includes dependencies of the weekly application. The plain project
loads independently of the science declarations, sample reader and lake readers.

## Optional science page preview

The [implementation plan](../IMPLEMENTATION_PLAN.md#pages-and-notebooks) separates an operational page from exploratory notebook cells. The preview implements this for [Lightning](../phenomenologies/lightning/phenomenology.toml) and [Fire](../phenomenologies/fire/phenomenology.toml). Both use the same Python renderer.

### Preview a science page

From the repository root, start the offline preview.

```sh
uv run --locked constellation-insights validate
uv run --locked constellation-insights preview --fixtures --port 8767
```

Open [Lightning](http://127.0.0.1:8767/p/lightning/), select **6h**, then open Fire. The URL carries the window to any destination that supports it. With the included samples you should see 248 flashes and then 72 detections. Each page labels its sampling limitations. Omit `--fixtures` for the empty state. The preview has no live reader and writes nothing to the lake.

In a second terminal, open the [Fire notebook](../notebooks/phenomenologies/fire/notebook.py).
It composes the same measurements, metrics and histogram alongside a globe.

```sh
uv run --locked marimo edit notebooks/phenomenologies/fire/notebook.py
```

The notebook reads its window choices from the manifest. Its dropdown reruns the cell that opens the page. In a fresh notebook, the minimum example is

```python
import constellation_insights as ci
from constellation_data.fixtures import sample

page = ci.page("lightning", window="6h", read=sample)
view = page.show()
view
```

`read=` is the loader you choose. It is called as `read(root, address, interval)` and
returns a `constellation_insights.science.page.Selection`. Without it the page has no data.

Inspect `view.metrics.peak.text`, display `view.panels.distribution` or get a copy of the selected rows with `page.read("flashes").frame()`. Both hosts select the same UTC interval, including the start and excluding the end. The preview builds all declared windows at startup. Restart it after edits.

### Change the layout once

To change only the notebook, pass a component to `page.show` in a cell. To share that layout with the preview, put this code in `phenomenologies/lightning/page.py` and leave the notebook's call as `page.show()`.

```python
import constellation_insights as ci


def build(page):
    return page.show(
        ci.ui.hist(
            page.read("flashes"),
            id="distribution",
            title="Flash energy (fJ)",
            x="energy",
            bin=0.5,
            xscale="log",
        )
    )
```

The same [histogram function](../src/constellation_insights/ui/components.py) handles a TOML panel and a Python call. The bin width for a log axis is measured in decades. Explicit panels replace the declared panels and keep the page metrics and coverage notes. The preview executes trusted local `page.py` builders. It never runs a notebook. Keep private calculations in the notebook.

### Add a preview page with existing measurements

1. Copy the Fire manifest into `phenomenologies/fire_power/phenomenology.toml`. Give the page a distinct title and adjust the bin width. Keep the read address to reuse Fire detections.
2. Run `constellation-insights validate` in the locked environment. It checks the declared layouts against each offline window without executing custom Python.
3. Restart the preview. The [server](../src/constellation_insights/server/preview.py) discovers the folder through [declare.load_pages](../src/constellation_insights/config/declare.py) and adds `/p/fire_power/` to navigation. An editable notebook is optional.

A new offline dataset needs a file under `data/samples` and a [fixture binding](../data/preview.toml) from its logical read address to the file and measurement field. The JSON supplies a description, a unit and records with a UTC time and numeric value.

### Scope of the preview

The renderer supports a single merged read, count, minimum, maximum, median and histogram panels. Each metric and panel has a stable ID. Maps, filters, event models, long-window summaries and live data remain future work in the preview. `ci app` has them for notebooks, through [workspaces](#layouts-and-workspaces), [Earth views](#earth-views) and [Studio views](#studio-views). The existing weekly application still runs separately through `constellation-insights serve`. Its State of Health page uses the [generic notebook](../notebooks/soh/generic/notebook.py).
