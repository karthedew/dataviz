# Compose a notebook application

Start with the [directory layout](../IMPLEMENTATION_PLAN.md#target-shape). An ordinary
contribution needs a Marimo notebook and a menu entry in the root TOML file. Fire and
Lightning also use the [optional science reader](../src/constellation_insights/science/).

Run from the repository root with Python 3.14.

```sh
uv run --locked constellation-insights app --check
uv run --locked constellation-insights app
```

Open [the globe](http://127.0.0.1:8766/). Explore satellites and ground stations in
**Bodies** or switch to **2D Map**. In the toolbar calendar, choose **Last 6 hours**
and **Apply time range**, then open
**Phenomenologies → Lightning**. Switch to **Fire**. The six-hour sample shows
248 flashes and 72 fire detections. Click a satellite on the globe to inspect its mission,
instruments and orbit in the sidebar.

Each notebook runs in a panel beside the map. Use the expand button for the whole
workspace. Close the panel or click the application title to return to the globe.
Switching notebooks in the same tab keeps the camera, layers and replay cursor in place.
Copy the URL to share a notebook and its declared choices. The calendar bounds the
replay and the notebook data. The replay cursor and the length of the trail drawn behind
it stay local to the globe.

To verify a custom selection, choose December 11, 2026 and set **From** to 10:01
and **To** to 16:02 UTC. Apply the range. The bundled files contain 187 Lightning
flashes and 159 Fire detections during that interval. The calendar also offers 6 hours,
24 hours, 3 days and 7 days ending at the sample cutoff. Live polling and publication
history belong to the weekly server. The composed demo has only one bundled week.

## Develop a notebook

From a feature branch, pick a short ID such as `aurora` and run one command.

```sh
uv run ci dev aurora
```

The first run creates `phenomenologies/aurora/notebook.py` and opens the local Marimo
editor. The editor uses the project environment, so the CI package is already available.
Running the same command again opens your work without replacing it. You can also use a
registered ID such as `lightning` or a project-relative path such as `notebooks/quality.py`.

The starter has three cells. The first imports `constellation_insights` and displays
`controls = ci.ui.controls()` in the editor. The next reads `state = ci.state(controls)`.
Existing notebooks can call `ci.state()` alone for the configured defaults in development.
Changing a dropdown reruns cells that read `ci.state(controls)`. Select **Custom** to
use the UTC start and end fields in the editor. Replace the last cell with
your analysis. In the hosted app, the shell draws the controls and the same code reads
the shared URL state. No editor-only code needs removing before review.

To see the draft inside the full menu, use a second terminal.

```sh
uv run ci dev aurora --preview
```

Open the [local draft preview](http://127.0.0.1:8767/). The draft opens directly in the
same shell. Your checked-in menu stays unchanged. Save in Marimo and restart the preview
to pick up edits. Use `--port` for another port. Both author modes bind to loopback.
Marimo protects the editor with a local token. Keep its URL private. Only edit trusted
notebooks because their cells execute as your local user.

## Submit a notebook for review

```sh
uv run ci register aurora --title "Aurora"
uv run ci check
```

Registration appends a page to the local TOML file. It never commits, pushes, merges
or deploys. You can also write the entry by hand. The check lists resolved routes and
runs strict Marimo checks on the registered files without executing their cells.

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
the weekly globe and uses the registered pages for the toolbar directory. Add
`toolbar_icon = "satellite"` to a page entry to give it a direct shortcut beside the
directory. Use an icon from the [bundled set](../src/constellation_insights/assets/vendor/icons.json).
The first request loads the repository's sample files in memory. The server caches up
to five rendered globe intervals and renders each browser's choices separately.
The globe requires the sample catalog in this checkout. It uses the [shared place
index](../scripts/geography/README.md) and can serve [seasonal basemaps](../scripts/imagery/NASA.md)
and [regional imagery](../src/constellation_insights/assets/tiles.md#offline-regional-imagery).
Notebook authors can use any data source.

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

For the repository's sample reader, the following cell applies either form of
shared state to a declared page, including its metrics and histogram.

```python
page = ci.page("lightning", fixtures=True, state=state)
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
| Preset | `{"window": "6h"}` | Last six hours ending at the configured cutoff. The sample reader uses the matching cutoff in `data/preview.toml`. |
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
| Read `ci.state()` | The active notebook receives an immutable mapping of strings. Standalone notebooks can supply their own defaults. |
| Refresh, share or go Back | The URL reconstructs the selection. A link restores the same data only when the notebook reads a fixed version. |

The [loader and state transitions](../src/constellation_insights/application.py) use only
the standard library. Uvicorn serves the [Starlette application](../src/constellation_insights/server/application.py).
Starlette handles page routes and preference updates. It mounts Marimo's ASGI app
with a path for each registered notebook and passes choices into the active frame
as prefixed query parameters. The wrapper keeps Marimo routing separate from the app URL.

A calendar change reloads the globe and active notebook. Local controls may reset. Keep the state
small and public, such as a window, platform or model ID. Keep credentials, datasets and
mutable Python objects out of URLs. Independent tabs and users never share a global Python
dictionary. Live synchronization between users and high-frequency playback are outside
this implementation.

## Verify the package outside this repository

```sh
uv build --wheel --out-dir .local/composition-wheel
uv run --locked python scripts/check_notebook_wheel.py .local/composition-wheel/*.whl
```

The smoke check installs the wheel in a temporary directory and uses the locked dependencies.
It builds a plain project with one notebook and one TOML file, checks the dashboard,
calendar and place search, then opens a separate science project. The distribution
still includes dependencies of the weekly application. The plain project loads
independently of the science declarations, sample reader and lake readers.

## Optional science page preview

The [implementation plan](../IMPLEMENTATION_PLAN.md#pages-and-notebooks) separates an operational page from exploratory notebook cells. The preview implements this for [Lightning](../phenomenologies/lightning/phenomenology.toml) and [Fire](../phenomenologies/fire/phenomenology.toml). Both use the same Python renderer.

### Preview a science page

From the repository root, start the offline preview.

```sh
uv run --locked constellation-insights validate
uv run --locked constellation-insights preview --fixtures --port 8767
```

Open [Lightning](http://127.0.0.1:8767/p/lightning/), select **6h**, then open Fire. The URL carries the window to any destination that supports it. With the included samples you should see 248 flashes and then 72 detections. Each page labels its sampling limitations. Omit `--fixtures` for the empty state. The preview has no live reader and writes nothing to the lake.

In a second terminal, open the [Lightning notebook](../phenomenologies/lightning/notebook.py).

```sh
uv run --locked marimo edit phenomenologies/lightning/notebook.py
```

The notebook reads its window choices from the manifest. Its dropdown reruns the cell that opens the page. In a fresh notebook, the minimum example is

```python
import constellation_insights as ci

page = ci.page("lightning", window="6h", fixtures=True)
view = page.show()
view
```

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

The same [histogram function](../src/constellation_insights/ui/components.py) handles a TOML panel and a Python call. The bin width for a log axis is measured in decades. Explicit panels replace the declared panels and keep the page metrics and coverage notes. The preview executes trusted local `page.py` builders. It never runs `notebook.py`. Keep private calculations in the notebook.

### Add a preview page with existing measurements

1. Copy the Fire manifest into `phenomenologies/fire_power/phenomenology.toml`. Give the page a distinct title and adjust the bin width. Keep the read address to reuse Fire detections.
2. Run `constellation-insights validate` in the locked environment. It checks the declared layouts against each offline window without executing custom Python.
3. Restart the preview. The [server](../src/constellation_insights/server/preview.py) discovers the folder through [declare.load_pages](../src/constellation_insights/declare.py) and adds `/p/fire_power/` to navigation. An editable notebook is optional.

A new offline dataset needs a file under `data/samples` and a [fixture binding](../data/preview.toml) from its logical read address to the file and measurement field. The JSON supplies a description, a unit and records with a UTC time and numeric value.

### Scope of the preview

The renderer supports a single merged read, count, minimum, maximum, median and histogram panels. Each metric and panel has a stable ID. Maps, filters, event models, long-window summaries, Studio projections and live data remain future work. The existing weekly application and [State of Health notebooks](../notebooks/soh/README.md) still run separately through `constellation-insights serve`.
