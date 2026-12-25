# Constellation Insights implementation plan

Revised 2026-12-21. Start with the [architecture review](docs/constellation-insights-architecture.html),
[application layout](#target-shape) and [author workflow](#author-workflow).
The [science platform proposal](#optional-science-platform)
covers collection, storage and modeling separately.

The [distribution](pyproject.toml) is `constellation-insights`. The notebook interface
starts with `import constellation_insights as ci`. Run `uv run ci app` to serve the
reviewed application and `uv run ci dev <id>` to edit a local notebook.
Application environment variables use the `CONSTELLATION_INSIGHTS_*` prefix.

## Current priority — one application from independent Marimo notebooks

The first deliverable is the [notebook application](docs/composition.md). A scientist can
register any trusted Marimo notebook in [the app declaration](constellation-insights.toml),
read the tab's shared choices with `ci.state()` and display ordinary Python values and Marimo
outputs with `ci.ui.dashboard()`. The shell owns navigation, URLs and shared controls.
Each notebook chooses its own data source, calculations and local controls.

Today this repository selects `shell = "atlas"` to open on the existing 3D globe with its
Bodies sidebar, toolbar, 2D map and replay controls. A registered notebook fills the area
below the toolbar. Returning to the globe restores its camera, layers and replay cursor.
The toolbar calendar sets the interval for the replay and notebooks. The Overview draws
the products that `[app.atlas]` lists. Standalone projects can omit the globe.

**Design decision.** The application owns [Overview and its layers](#overview-and-atlas).
Phenomenologies define the measurement and model products that the application can
display. The app configuration selects which products appear on Overview. Atlas
provides the same configurable 3D globe and 2D Earth map to downstream notebooks.
Each notebook chooses its own layers and may omit Atlas entirely.

The application resolves each shared choice from the active URL, then the browser's
saved preference if enabled, then the TOML default. The shell passes the validated
values to the active Marimo session. A notebook reads an immutable snapshot with
`ci.state()`. Local widgets stay in that notebook. No sign-in is required. People
sharing a browser profile also share its saved defaults.

## Target shape

### Repository

A standalone project with the package installed can consist of two files.

```text
constellation-insights.toml     # [app], [[app.pages]] and optional [app.state.*]
power.py                        # a Marimo notebook
```

For this repository, put all active notebook entry points under `notebooks/`.
The tree below is the layout in use. The [author commands](#author-workflow)
create and open these paths.

```text
constellation-insights.toml       # reviewed routes, shared state and Overview layers
constellations/<id>/
  constellation.toml             # family defaults, instruments, members and SOH links
notebooks/
  phenomenologies/
    lightning/
      notebook.py                 # one Marimo graph
      models.py, charts.py        # optional ordinary Python modules
      views/                      # native Marimo Studio projects
        observations/             # default view
        models/                   # optional comparison of named results
        briefing/
        bulletin/
    space_weather/
      notebook.py
      views/
    weather/
      notebook.py
      reports.py
      views/
    earthquake/
      notebook.py
      catalog.py
      views/
    volcanology/
      notebook.py
      regional.py
      views/
  soh/
    goes_18/notebook.py           # one workspace for the selected spacecraft
    goes_19/notebook.py
  shared/                         # project helpers used by multiple notebooks
src/constellation_insights/       # installed Python package and browser assets
tests/
docs/
```

Register just the entry point. Keep calculations in cells or extract them into
ordinary functions beside the notebook. Pass measurements and state as arguments.
Make project-qualified imports work in the editor, preview, tests and hosted app,
including two studies that both have a `filters.py`. Keep per-user state out of
module globals. Move reusable UI into the installed package.

The existing weekly catalog and the science preview use separate declarations in
`phenomenologies/`. Those files describe scientific data and displays. The app
menu comes from the reviewed configuration. When migrating, update the starter,
registry, spacecraft paths, Studio projects, CSS references and tests together.
Preserve the original [Lightning](notebooks/phenomenologies/lightning/notebook.py) and
[Space Weather](notebooks/phenomenologies/space_weather/notebook.py) experiences as the visual references.

All six original phenomenologies now have registered notebook entry points. The
Weather, Earthquake and Volcanology notebooks retain their reporting views;
Earthquakes also retains Story. They use the shared styling, layout and linked
selection interface and read bundled samples without opening a storage backend.
Report views do not construct maps they never display. See the
[performance measurements](docs/performance.md) for reproducible timing commands,
transfer reductions and the remaining session startup costs.

### Overview and Atlas

The application serves `/p/overview/` directly when the Atlas shell is enabled.
It owns the main globe, the 2D map option, Bodies, satellite tracks, the layer
controls and replay. A visitor can open Overview before any study notebook runs.
The existing [weekly overview](src/constellation_data/overview.py) is a separate
client of the renderer. The hosted home page needs no notebook registration.

| Responsibility | Defined by |
| --- | --- |
| Which satellites appear, their instruments and health links | The selected [constellation packages](#constellations-and-satellite-health). Join the tracks by stable spacecraft ID. |
| What a measurement or model result means | Its phenomenology. Each named geographic product identifies the observations or model output, time and location, units where applicable, coverage and source revision or model run. |
| Which products visitors can see on Overview | The reviewed app declaration selects products across phenomenologies and sets their initial visibility. Visitors can toggle the available layers. |
| How Earth and its layers are drawn | Atlas provides the 3D globe and 2D map, shared geography and replay rendering. A layer describes how to draw a product, such as flash points or storm outlines. |
| What appears in a study | The notebook chooses a view, inputs and controls in Python. It can also display a local calculation while evaluating a new model. |

**Configuration.** The loader accepts this section and reports unknown, duplicate
and non-geographic products. The app declaration also lists weather and earthquake products.

```toml
# constellation-insights.toml
[app.atlas]
layers = [
  { product = "lightning.flashes",     visible = true },
  { product = "lightning.storm_cells", visible = false },
  { product = "fire.detections",       visible = true },
]
```

Here Lightning supplies two independent products, flash measurements and candidate
storm cells from a named detector. Fire supplies detections. The globe opens with
flashes and fire detections visible. Storm outlines are available in Layers. An
unlisted product remains available to its study. This extends the weekly
[`overview` setting](phenomenologies/README.md) from a choice per study to a
choice per product. Keep the notebook menu, collection settings and product
visibility independent. Selecting a layer never triggers model execution.

Resolve the product names against the declared geographic outputs without
executing notebooks. Report unknown, duplicate or non-geographic entries during
validation. If a valid product lacks coverage for the UTC window, label it
unavailable and keep the other layers usable. Switching between 3D and 2D keeps
the same product identities, time window, visibility and replay cursor.

**Use in a notebook.** Start from the [layer workshop](notebooks/layers.py) and
[`plots.replay`](src/constellation_data/plots.py). Extract the Earth views so
they work inside a Marimo layout without the Overview page, global toolbar or
weekly sample reader. For example, Lightning uses the following helper with two
layers prepared from its active measurements and detector result.

```python
flash_map = ci.ui.atlas(view="tiles", layers=[flash_points, storm_outlines])
```

Use `view="globe"` for 3D. A notebook can start with a different projection and
layer set from Overview.

**Opening a study from Overview.** Save the current Overview view in this tab.
Initialize the notebook's Atlas view once with the geographic location and
replay time from Overview. A 2D notebook map can start at the same place as the
3D globe. The notebook keeps its own projection and layers. Panning, zooming,
playing the replay or changing models in the notebook leaves Overview untouched.
Returning to Overview restores its camera, layer visibility and replay position.
The toolbar's UTC window stays shared. Moving a replay cursor is a local action.

**Check the boundary.** Change only the app layer list and confirm both Overview
projections offer the revised products while the menu and data collection stay
unchanged. Pause the globe over a storm at 14:20 UTC. Open Lightning in 2D and
verify the same location and time with Lightning's own layers. Pan elsewhere,
advance to 14:40 and switch models. Check that the notebook stays at the new
location and time. Return to Overview and verify the original globe, layers and
14:20 cursor. Check Lightning separately in the editor. Open an SOH grid and a
plain project without loading an Earth view in either notebook.

### Constellations and satellite health

The `[app]` setting selects the constellation packages to include. Each
package declares its own members. This extends the current
[GOES-R declaration](constellations/goes-r/constellation.toml). The abbreviated
example shows the relevant fields and the notebook paths.

```toml
# constellation-insights.toml
[app]
title = "Constellation Insights"
shell = "atlas"
constellations = ["goes-r", "jpss"]
```

```toml
# constellations/goes-r/constellation.toml
name = "GOES-R"
agency = "NOAA"

[satellites.51850]
name = "GOES-18"
soh_notebook = "notebooks/soh/goes_18/notebook.py"

[satellites.60133]
name = "GOES-19"
soh_notebook = "notebooks/soh/goes_19/notebook.py"
```

Compile the selected packages into one read-only catalog at app startup. Inherit
agency, instruments and display defaults from the constellation unless overridden.
Use the NORAD ID as a stable string key. Validate unknown families, duplicate
identities, invalid instrument references and missing or out-of-project notebook
paths. A plain project can omit constellations. Keep data collection settings
independent of the website's selection.

Use the same catalog for Bodies, globe labels, satellite details and SOH headers.
Join tracks and measurements to the configured members by ID. A satellite without
a track remains in Bodies and a missing measurement is shown as unavailable.
Expose a health link only for an enabled satellite with a reviewed notebook
binding. Derive its route from that binding, carry the UTC window, and resolve the
satellite from the route on direct entry. The browser never supplies a Python path.

The host supplies a common header with name, constellation, agency, NORAD ID and
instrument list. Each SOH notebook contributes **only a grid** below that header.
The header consumes no grid cell. A notebook can read the resolved metadata through
the `ci.satellite()` helper. No spacecraft name or ID needs to be hard-coded
in its cells. Shared metadata comes from Git. Each visitor chooses a satellite
independently. Validate the new paths in both the registry and declaration loader
when migrating the existing flat SOH notebooks.

### Active notebook workspace

The application shell owns one toolbar, navigation, shared state and Overview.
On a notebook route, the notebook chooses the layout below the toolbar. It can
place an [Atlas view](#overview-and-atlas) alongside other outputs or use the
entire workspace for analysis. Today's fixed side-by-side layout is a prototype.

The Python interface takes existing CI visualizations and Marimo outputs.
See the [worked Lightning example](docs/lightning-workspace.md) and its
[runnable Models experiment](notebooks/examples/lightning_models.py).

```python
observations_view = ci.ui.workspace(
    left=layers,
    main=flash_map,
    right=lightning_explorer,
    grid=ci.ui.grid(
        ci.ui.row(timeline, height=160),
        ci.ui.row(flash_rate, energy_distribution),
        ci.ui.row(storm_table, height=360),
    ),
)

health_view = ci.ui.grid(
    ci.ui.row(voltage, current, temperature),
    ci.ui.row(calibration_history, height=360),
)
```

- `left`, `main` and `right` are independently optional. Render only the supplied
  regions. The main visualization takes the remaining width. A single region fills
  the row. Two side panels without a main visualization share the width. With no
  top regions the grid starts directly below the toolbar.
- A grid contains one or more explicit rows. Each row accepts one, two or three
  outputs. Their count determines the equal-width columns for that row alone.
  Reject an empty row or a fourth output with a row-specific error. A workspace
  needs at least one visible output.
- Accept any object Marimo can display in a layout. Pass a finished figure,
  `mo.ui.table`, form, stack, tabs, text or CI component directly. Preserve the
  original widget and its reactive value. No plot registry or chart specification
  is required. A plotting library can supply its own Marimo-compatible wrapper.
- Start with a default height of 240 CSS pixels. A positive integer `height`
  overrides that row's default. Give charts the available space and let rows grow
  for content that needs more room. On narrow screens stack cells in reading order,
  applying the row height to each plot. Resizing never reruns a data query.
- Authors choose the outputs and layout in Python. The host configuration selects
  notebooks and shared defaults. The UI package supplies HTML, CSS and JavaScript
  once per rendering context. The notebook can display its workspace in the editor
  without embedding the full application inside the host.
- Lightning can use an Atlas view in the main region and
  Measurements and Events tabs in the right panel. Space Weather stacks the
  selected flare and sunspot group above the flare catalog in that same slot.
  A panel can contain several components. SOH always uses a grid alone.

### How visualizations communicate

One workspace owns its current selection. A component can publish a user action,
read a selection, or do both. No component needs another component's DOM element,
Python variable name or callback. Use the existing [solar disk](src/constellation_insights/assets/solar-disk.js)
and [storm replay](src/constellation_insights/assets/storms.js) as reference behaviors.

Displaying an output requires no interaction code. Link compatible outputs once
by a shared selection and a stable key. Automatically highlight matching records
where supported. A native table can publish selected IDs from its `.value`. An
adapter must explicitly support receiving a selection to highlight rows in return.
Static figures can stay unchanged or be redrawn by a dependent Python cell.
Brushing previews a range. **Filter** narrows only the declared outputs.
**Use as application time range** independently commits a new UTC window.

| Scope | Examples | Lifetime |
| --- | --- | --- |
| Application | UTC range, selected spacecraft | Validated URL in this tab. Save only explicitly persistent preferences. |
| Notebook | Selected flare or storm, active model, filters | One study. Carry declared selections between Studio views with the shareable URL. |
| Local interaction | Hover, crosshair, camera motion, replay tick | Browser memory. A linked group can share a cursor without changing the active time range. |

The catalog describes available entities. The current selection references them by
ID. Each notebook specifies which outputs share a value and how each reacts.
In this example the list and disk can both select a flare. The chart
keeps its full time series and highlights the peak. The detail panel filters to
one event.

```python
flare = ci.ui.selection("flare", source=flares, key="id")

observations_view = ci.ui.workspace(
    main=ci.ui.solar_disk(flares, selection=flare),
    right=ci.ui.table(flares, selection=flare),
    grid=ci.ui.grid(
        ci.ui.row(ci.ui.time_series(flux, marker=flare.field("peak"))),
        ci.ui.row(ci.ui.details(flares, selection=flare), height=160),
    ),
)
```

1. A user selects a pin or table row. The component emits the stable flare ID,
   scoped to the active study and data version. The workspace validates the ID
   against the selected data, applies one change and publishes the new state.
2. Update subscribed outputs from that state. Rendered changes do not emit another
   selection. Ignore repeated values. Highlighting preserves context. Filtering
   happens only where requested. A local selection leaves the application clock alone.
3. For a calculation requiring Python, expose the committed selection through a
   Marimo UI value. Only dependent cells rerun. Tag requests with the selection
   revision and discard stale results. Keep pointer motion and playback in JavaScript.
4. When a range, model or dataset changes, revalidate the selection. Clear an
   unavailable event and dependent highlights together. A deep link to a missing
   event should report that it is unavailable. Never silently select another event.

Selecting a flare sets the linked time cursor to its peak. A click on an event
marker can select the event by ID. Clicking an arbitrary time moves the cursor
only. Two flares can peak at the same time. Never infer identity from a timestamp
or the nearest row. For SOH, a shared UTC cursor can link different sampling
rates. Make any nearest-sample tolerance explicit and show gaps when exceeded.

Start with a browser store per mounted workspace and a single Marimo binding for
committed changes. Keep `ci.state()` as an immutable snapshot of application choices.
The host owns shared URL updates. Exchange only declared values with a mounted
notebook and validate the sender and active frame. A new tab or Studio session
rebuilds its own state. Avoid a process-wide mutable object or a network request
for every component interaction.

### Native Marimo Studio views

Phenomenologies use native Marimo Studio projects. Each view can compose a different
workspace from the same notebook outputs. **Observations** is the default. Offer
**Models**, **Briefing**, **Bulletin** and other named views when present. Measurements and Events
remain within Lightning's Observations view. Show the view selector only when there
are multiple choices. SOH notebooks use ordinary Marimo with a single workspace and
no Studio project or view selector.

Use the notebook's Studio metadata for view discovery and the default. Add these
lines inside the notebook's inline script metadata.

```python
# [tool.marimo-studio]
# default = "observations"
# view_root = "views"
```

Each named folder holds a `view.toml` and, for the existing vanilla projects,
an `index.html` with [Studio output bindings](https://marimo-team.github.io/marimo-studio/) such as
`<marimo-output value="observations_view"></marimo-output>`. Generate the default
Observations project with the starter. Scientists can compose the workspace in
Python and keep the standard template.

Register the notebook once in the app. Mount its `marimo_studio.create_asgi_app`
at a stable prefix such as `/notebooks/lightning/` and let Studio serve its named
paths underneath. Run the child app's startup and shutdown with the host. Discover
views from Studio and preserve the selected view in the outer shareable URL.
The host uses native Studio mounts for notebooks declaring named views and regular
Marimo mounts for notebooks without Studio projects. Both share the host lifecycle.

Carry the shared time interval and any explicitly shared science selections across
views. A new Studio URL can open another session. Reconstruct the selection from
validated values, including a data version when reproducibility requires one.
Local widget values stay local unless deliberately shared. Test direct opening,
switching views, refresh and Back with a non-default time range. Check all eight
upper-row combinations, mixed one-, two- and three-cell rows, height overrides,
narrow screens and two different SOH grids with the same header. Verify bidirectional
selection, clear, stale responses and isolated browser tabs. The hosted view has
one toolbar.

### Models in a phenomenology notebook

**Switch models in Observations.** A named model determines the active measurements,
events or both. Place one selector above the Measurements and Events tabs so it
stays visible in either tab. Keep the map, camera, UTC range and notebook in place.
The optional **Models** Studio view can compare alternatives and apply a choice
to Observations through the same selector state.

Each named choice resolves to a complete pair of outputs. Start with a declared
baseline for the study. Inherit unspecified outputs from that baseline so each
choice behaves the same way regardless of the previous choice. A scientist can
offer independent controls for compatible measurement and event variants.
Record the resolved choices when sharing a custom combination.

| Change from baseline | Lightning example | Effect |
| --- | --- | --- |
| Measurements | Display flashes at or above median energy | Refresh markers, table, metrics and plots. Retain the original clusters and report visible and total members. |
| Events | Reduce the cluster radius from 25 to 15 km | Replace outlines, catalog, memberships and replay while retaining all measurements. |
| Both | Detect clusters on the bright flashes | Feed the screened rows to the detector and display the new measurements and events together. |

Declare whether each detector consumes the source, the active measurements or
another named input. Bind a published result to its actual input revision and
parameters. A model can also calculate either layer in notebook cells or a nearby
Python module. A visual filter never reruns detection on its own.

Resolve both outputs for the same model change before displaying them together.
Reuse compatible results, discard stale responses and report missing coverage
separately from zero detections. Retain a selected measurement by stable ID if
still present. Stop incompatible replay and clear the old event selection when
its run changes. Keep the active model ID, parameters and input revision scoped
to this study and browser tab. Leave the source data and shared clock untouched.
See the [working Lightning example](docs/lightning-workspace.md).

### Package

Keep the application in one distribution, organized by responsibility. The root
exposes the notebook facade and command entry point. Existing collection and
weekly publishing code belongs in the packages below; it is not an exception to
the organization. See [package responsibilities](docs/package-layout.md) for the
import rules and audit findings.

```text
src/constellation_insights/
  __init__.py, __main__.py       # notebook facade and command entry point
  _paths.py                     # installed assets and project discovery
  config/                       # declarations, schemas, validation, UTC and views
  authoring/                    # local notebook tools and starter templates
  cli/                          # notebook commands and existing operational CLI
  server/                       # HTTP, hosted context, shell, Overview and tiles
  ui/                           # Python layouts and reusable visualizations
    browser/                    # selection, lifecycle, catalogs, charts and solar UI
  geography/                    # places, outlines and MBTiles data access
  science/                      # scientific projections and optional declared pages
  storage/                      # sample decoding, queries, snapshots and lake adapters
  collection/                   # fetching, decoding and collection scheduling
  publishing/                   # derived products and weekly publication
  assets/                       # shared map engines, renderers and bundled resources
```

Move implementations and their callers together. Internal imports use these
packages; do not leave forwarding modules across the old flat directory. Preserve
`ci.state()`, `ci.ui`, `ci.app()`, `ci.places`, `ci.page()`, `ci.project()` and
`ci.satellite()` as the scientist-facing interface. Data-only operations must not
load a storage backend or HTTP host merely to decode values or describe a map.

- The declaration and time modules use the standard library. They can validate
  configuration without executing a notebook or opening a store.
- The UI works with notebook values and Marimo outputs. The optional science
  module calls the same UI with its own selections. A scientist can use any reader.
- The host owns HTTP, cookies, the shared toolbar and Overview. Keep the Overview
  composition in the host and the reusable Atlas views in the UI package. The
  current Atlas adapter uses the weekly sample and Icechunk. The plain shell can
  run from a wheel without the weekly catalog.
- The [wheel check](scripts/check_notebook_wheel.py) exercises a minimal project,
  verifies the plain app loads independently of the science and storage modules,
  then renders an example that opts into the science reader. The distribution still
  installs the weekly dependencies.

## Author workflow

| Change | Where to work | How to verify |
| --- | --- | --- |
| Add a phenomenology | `uv run ci dev aurora` creates `notebooks/phenomenologies/aurora/notebook.py` | `uv run ci dev aurora --preview` opens the draft in the shell |
| Open an existing study | `uv run ci dev notebooks/soh/goes_18/notebook.py` | Inspect it locally for GOES-18. A State of Health notebook needs no registration |
| Change shared controls | Edit `[app.state.*]` in the root TOML | Check the editor, a second notebook, and a separate browser profile |
| Share a chart or control | Add it to `ui/` and use it in the notebook | Test it on a plain table or native widget and in the installed wheel |

Run `uv run ci register aurora` to add the menu entry, then `uv run ci check`.
Submit the notebook and configuration together for maintainer review. After merge,
deploy the reviewed revision in run mode. The editor stays local. Automated merge
request checks wait for GitLab. See the [author guide](docs/composition.md#develop-a-notebook).

### What to reuse before changing servers

Keep one toolbar per tab. Each notebook chooses its panels, visualization and grid.
A scientist can register a study without changing the host, the data service or
the Overview layer list. See the [working examples](docs/composition.md#build-a-page-in-python).

| Responsibility | Reuse today | Remaining work |
| --- | --- | --- |
| Application declaration | [Application and State](src/constellation_insights/config/application.py) validate routes, choices and UTC intervals. | Resolve [configured satellites](#constellations-and-satellite-health) for the globe and SOH routes. |
| Application UI | [Shell renderer](src/constellation_insights/server/shell.py) builds navigation from the declaration. Both shells use the [calendar](src/constellation_insights/assets/time-picker.js). | Keep shell controls usable in the plain application so a package consumer can use them without the weekly catalog. |
| Notebook UI | [Python components](src/constellation_insights/ui/) expose dashboards, metrics, histograms, shared controls and a local range picker. A column mapping, data frame or CI selection can supply measurements. | Extract the next chart from a real notebook and test equivalent output for a plain table and a declared panel. |
| Globe and sidebar | The [Atlas adapter](src/constellation_data/overview.py) selects the replay. The [layer workshop](notebooks/layers.py) combines tracks, measurements and derived products. | Separate the reusable Atlas views from Bodies and the Overview page. Resolve the app's product list and let notebooks pass their own layers to the same renderers. |
| HTTP and runtime | [Starlette](src/constellation_insights/server/application.py) handles URL and cookie transport and mounts Marimo's run-mode apps. | A future FastAPI host can reuse the resolver, shell and Marimo mounts. Preserve the URLs and preference behavior. |

State-of-health integration tests select a configured satellite, open its notebook,
and obtain its stable ID and the same UTC interval through `ci.state()`. The notebook
also runs in the editor with local controls. Keep camera motion,
hover and playback ticks in the browser so they do not rerun Python cells.

The current application resolves each request independently. A change to the shared
selection reloads the page. If a future feature needs live changes from a notebook to
the shell, define the update, validation and tab ownership first. A server-wide mutable
selection would leak one visitor's choices into another visitor's view.

### Shared geography

Atlas supplies the same place index, search control, pin and label layout to
Overview and notebook Earth views, including in the local editor. The projection supplies
screen coordinates, visibility and camera controls. New phenomenologies can
use these without implementing a geocoder or a tile provider. A camera move
never changes the scientific selection. A notebook can explicitly select a
radius, retain the original observation IDs and use the resulting distances
in its analysis.

The current [Python interface](scripts/geography/README.md) is `ci.places`.
Preserve it in the page facade and let `ci.ui.map` accept the same city,
coordinates or `Place` as the current figure library. Save the resolved WGS84
coordinates, radius and optional GeoNames ID with a geographic analysis.
The [offline index](scripts/geography/build.py), [monthly Blue Marble
basemaps](scripts/imagery/NASA.md) and [regional photos](src/constellation_insights/assets/tiles.md#offline-regional-imagery)
are display resources with their own provenance. Keep them separate from
the Huron observation catalogs. The UTC replay month selects the matching
2004 basemap for seasonal context. If imagery supplies measurements to
a model, register that input as a versioned scientific dataset.

## Optional science platform

The remaining sections record a longer-term proposal for teams that operate a
data service. The proposed manifests, workflow commands, deployment phases and
storage choices apply to that service. A notebook can also use other systems.
The [application layout](#target-shape) and [author guide](docs/composition.md)
describe the current notebook workflow.

Constellation Insights is also the name of the first Huron organization. The running
kind lakehouse is the development environment for this proposal. The proposed reset
assumes disposable development data and no migration of old publications. The switch
and any deletion of old data are separate from creating the new bucket.

### Science platform goals

1. **A scientific data store.** Browse Constellation Insights by provider and satellite. Read a single
   named array with its coordinates or open related arrays as a dataset.
2. **Reproducible studies.** Prepare observations once. Compare several algorithms on the
   same observations, keep their results separate and replay the events each one identifies.
3. **Composable notebooks.** A phenomenology folder holds the page, notebook, Studio views,
   datasets and event models. Adding one requires no change to the core.
4. **One loader and one workflow controller.** Declarations describe the data and its dependencies.
   Airflow starts the controller, which schedules independent work concurrently.
5. **Selective deployment.** Teams edit `constellation-insights.toml` in a checkout.
   GitLab merge requests get checks and previews. One release image runs the site and the controller.
6. **Fast pages with defensible numbers.** Every reported result can be traced to the data,
   coverage and method behind it. See the [performance budgets](#budgets).

### Proposed data service decisions

| Area | Decision |
| --- | --- |
| Development | Keep using the full stack. Start Constellation Insights from empty repositories, collect live data and re-fetch available history |
| Existing system | Retire all six DAGs, weekly publication and its reader, maintenance, old commands, old links and notebook API. Preserve the application Overview and reusable Atlas views. No parallel polling, conversion, redirects or shims |
| History | Start a new collection history at reset. Keep source revisions from then on. Explicit development resets may discard an entire generation |
| Organization | One bucket per Huron organization → provider catalog → constellation namespace → satellite repository. Networks use the same pattern |
| Scientific data | ArrayFrames with named dimensions, coordinate references and scientific attributes. Preserve the provider's own product level |
| Processing | Keep single-platform work with the satellite. Give combined observations and independent models their own repositories by phenomenology |
| Lightning | Collect all 60 minutes from both GOES spacecraft from the first run. Expose gaps and overlaps |
| Pages | TOML manifests, a common renderer, editable notebooks locally or in MarimoHub, Briefing and Bulletin views in Studio |
| Exploration | Keep sharing and event replays. Remove Findings and story groups |
| Backup | Optional per deployment and off in development |

Start with the [interactive architecture guide](docs/architecture.html) or the
[nine editable UML diagrams](docs/architecture.puml). For implementation details see
the [science workflow](#science-workflow) and [notebook facade](#notebook-facade).
The [storage layout](#storage) proposes the exact slugs, the `phenomenologies` catalog for our own
results and the boundaries between repositories. [CONTEXT.md](CONTEXT.md) defines the vocabulary.

### Data service status

**Development setup, 2026-12-19.** The RustFS bucket `constellation-insights` exists and
was verified empty. Huron's managed development config declares the organization at
authorization revision 2. Repeated in-memory startup verified the declaration. The local
Huron cluster had no API deployment, so live reconciliation, native bindings, catalog
provisioning and workflow cutover remain outstanding. No grants or data were moved.

The existing [Polaris client](src/constellation_data/storage/polaris.py) addresses one catalog and one namespace
and prefixes repository names. The [array contract](src/constellation_data/storage/contract.py) already describes
CF-1.11 fields. The [writer](src/constellation_data/storage/lake.py) assigns generic dimensions that the reader
later reconstructs. The website still reads a sampled weekly Atlas.

Scratch prototypes proved individual parts of the previous design. A local loader, writer,
controller and event prototype passed 770 Python and 134 Node tests. Fire and lightning pages,
Studio, deployments, previews and documentation were tried separately. Those results inform
this plan. They do not verify the new catalog layout, ArrayFrames, competing models or a full
deployment. See [what remains unverified](#not-checked).

### Proposed science repository additions

The data service can add declarations beside the existing notebooks as needed.
Collection, derived datasets and event detection belong to the data workflow.
The app loader reads only `[app]`.

```text
constellation-insights.toml
constellations/<id>/constellation.toml       # shared instruments and defaults
constellations/<id>/satellites/<slug>.toml  # one file per spacecraft
sources/<id>/source.toml, adapter.py
phenomenologies/fire/
  phenomenology.toml            # the page
  datasets/detections.toml      # derived datasets, with a .py beside "python" ones
  models/<id>.toml              # measurement transforms and event detectors
  events/<kind>.toml            # event schema, context and replay
  page.py                       # optional reusable component builder
  panels.py, assets/            # optional custom panels
  tests/
events/tag.toml, events/tags/   # reviewed selections and their event kind
data/                           # explicit local fixtures for tests and offline demos
website/                        # documentation, served at /docs/
deploy/                         # chart, kind settings, release script
```

Remove the weekly publishing path and its dependent entry points together. Reuse scientific
calculations, instruments, plots and test cases where they still serve the new design. Keep
fixtures independent of any files in `.local/`. The repository must build from a clean checkout.

## Science workflow

Design for four common changes. Each has one starting point.

| I want to… | Edit | The application supplies |
| --- | --- | --- |
| Enable a constellation or change a default | `constellation-insights.toml` | Selection, validation and an explanation of which tasks and pages change |
| Add a spacecraft to a known feed | One file under `constellations/<family>/satellites/` | Shared instruments, fetch expansion, repository address, navigation and dependent datasets |
| Study a measurement | A notebook using `ci.page` and `ci.ui` | Data access, time controls, sidebar, rendering, replay and sharing |
| Publish another filter or detector | A model declaration and optional implementation beside it | Input checks, scheduling, versioning, storage, sidebar discovery and comparison |

### A constellation can grow one file at a time

This alternative file split is a future data-service migration. The application
design above retains today's inline `[satellites.<id>]` tables. If the files
are split later, the same catalog must still supply the website and data service.
Declare each member in one place.

The folder is the stable family ID. Its short manifest supplies shared defaults and instrument
metadata. For a large payload, allow separate `instruments/<slug>.toml` files, with one
definition per instrument. A satellite inherits the family payload unless it lists a subset.
Optional model geometry, descriptions and links can be added independently.

```toml
# constellations/goes-r/constellation.toml
name = "GOES-R"
operator = "NOAA"

[instruments.glm]
name = "Geostationary Lightning Mapper"
```

```toml
# constellations/goes-r/satellites/goes-19.toml
name = "GOES-19"
norad = 60133

[providers.noaa]
bucket = "noaa-goes19"
```

The bucket in this satellite declaration is an **upstream download location**. Our
organization's storage and credentials stay out of constellation files. The equivalent
GOES-18 file uses `51850` and `noaa-goes18`.

```toml
# sources/noaa_glm/source.toml, request section
provider = "noaa"
product = "GLM-L2-LCFA"
every = "10m"

[[request]]
select = { constellation = "goes-r", instrument = "glm", binding = "noaa.bucket" }
bucket = "{noaa.bucket}"
prefix = "GLM-L2-LCFA/{day:%Y/%j}/{hour:%H}/"
```

Compile one request per matching member and product. Keep the feed's hostname policy, byte
limits, decoder and source schema in the source package. Validate substitutions against the
host policy before making any request. Shared feeds such as SWPC are fetched once and routed
by the platform in each observation. CelesTrak expands enabled NORAD IDs automatically.
A new protocol needs an adapter. A new instrument product needs a declaration. Neither belongs
in the scheduling code.

**Configuration at scale.** Use the path as the component ID. Resolve explicit member values
over family defaults. Reject duplicate identifiers, ambiguous aliases, repeated NORAD IDs,
unknown fields, incompatible dimensions and cycles. Show the file, key and relevant dependencies
for each error. Keep the full declared inventory separate from the enabled subset.

```sh
constellation-insights new constellation goes-r
constellation-insights new satellite goes-r goes-19 --norad 60133
constellation-insights validate
constellation-insights plan --explain goes-19
```

The generator writes a minimal example and leaves existing files alone. The explanation shows
inherited fields and their origins, selected sources, expanded requests with secrets removed,
estimated budgets, missing bindings, destination repositories, models and affected pages.
Generating or validating config never provisions resources. Reconcile infrastructure separately.

### Notebook facade

A notebook using the proposed science facade starts with a page name. The manifest supplies the default reads, models,
navigation, time window, metrics, list, map, details, replay and right sidebar. Library callers
need one import. All API examples below describe the proposed interface.

```python
import constellation_insights as ci

page = ci.page("lightning")
view = page.show()
view
```

To customize an analysis, ask for the active measurements by alias and call the components
you need. For example, in a short window a scientist can examine the top tenth of flash energies.

```python
page = ci.page("lightning", window="6h", measurement_model="quality")
flashes = page.read("flashes")
energy = flashes.array("energy").to_xarray()
threshold = float(energy.quantile(0.9, skipna=True)) if energy.size else float("nan")
bright = flashes.where("energy", ">=", threshold)

view = page.show(
    ci.ui.map(bright, color="energy"),
    ci.ui.hist(
        bright,
        x="energy",
        bin=0.25,
        xscale="log",
        id="bright",
        title="Brightest tenth by energy",
    ),
)
view
```

`page.show` replaces the named content while keeping the application shell. Label subsets
and the denominator of their statistics. Here the map and histogram show the subset and the
event catalog still describes its recorded input population. A scientist can override the
sidebar with `ci.ui.explorer(...)`, add reusable panels with `ci.ui.custom(...)`, or put
an arbitrary plot in another cell. No storage address, scheduling, DOM or routing code belongs
in the notebook.

**Two extension points.** A reusable operational layout belongs in an optional `page.py`
function `build(page) -> View`. The server and notebook can both call it. Its inputs are
declared and it runs without a marimo kernel. Private exploratory cells stay in `notebook.py`
or a study. Sharing the operational page never executes those cells. A scientist can promote
a useful calculation by declaring a model or dataset alongside the page.

### Operational models in the explorer

Use the [same selector](#models-in-a-phenomenology-notebook) for published results
and notebook calculations. Hide undeclared sections. Keep the selected period
and map position while users switch sections.

| Section | Lightning example | Effect |
| --- | --- | --- |
| **Measurements** | Energy, quality, instrument, coverage, record list | Inspect or narrow the active measurements. Report selected and total counts |
| **Model selector** | Bright flashes, compact clusters or bright flash clusters | Switch the active measurements, events or both. Optionally open Models to compare alternatives |
| **Events** | Candidate storms, reviewed tags, replay and compare | Show the selected run's events, exact members, scores, duration and provenance |

A single immutable selection drives the page, all controls, the notebook and Studio. The
framework binds the same state to browser controls and marimo widgets. A changed control
produces a new selection. Model choices are explicit and typed.

- **Measurement models** return a mask or transformed arrays with units, output schema and
  a mapping to source observation IDs. Never mutate original arrays. Refresh every affected
  metric, list, map and plot together. A visual filter changes what is visible only.
- **Event models** return events and membership for a declared measurement input. Selecting
  a different detector changes the event layer independently. Clear an incompatible selected
  event and stop its replay. A reviewed tag set can be selected alongside a detector.
- **Compatibility** is checked against the actual input revision and measurement model. If a
  screen hides members, show “12 of 20 members visible” with an action to inspect all 20.
  When a detector requires a different input, label that run's basis. Offer an explicitly
  compatible run or show that a new run is needed. Never relabel an old run as newly computed.
- **Execution** can use a materialized result or a reviewed notebook calculation on
  pinned inputs. The browser selects a known name and validated parameters. Publishing
  a shared product through this controller requires a declared, versioned calculation.
  A missing or empty result keeps the sidebar usable.

```python
base = ci.page("lightning", window="6h", measurement_model="quality")
cells = base.events("storm", model="cells")
density = base.events("storm", model="density")
comparison = ci.ui.compare(cells, density, by="observation_id")
view = base.show(
    comparison, sidebar=ci.ui.explorer(measurements="flashes", events="storm")
)
```

Require matching pinned inputs for a like-for-like comparison. Report shared and unassigned
flashes, splits and joins. For runs based on different populations, show their differences
before comparing counts. Keep both results addressable and never pick a winner implicitly.

## Storage

### One bucket per Huron organization

Start this deployment with **Constellation Insights**. Use `constellation-insights` as
its Huron organization name and `s3://constellation-insights/` as its bucket on the development
RustFS endpoint. Bind the actual bucket to the organization ID in infrastructure configuration.
A display name change must never move data. Each additional organization has its own bucket.

| Responsibility | Owner |
| --- | --- |
| Organization, logical catalogs, namespaces, grants, descriptive metadata, relationships and audit | Huron |
| Bucket, access policies, versioning, lifecycle, optional backup and initial catalog provisioning | Lakehouse operator |
| Native analytical namespaces, Icechunk registrations, Iceberg tables and scoped storage credentials | Polaris |
| Array schema, chunks, commits, snapshots and branches | Icechunk and the Constellation Insights writer |
| Source selection, processing, model runs and publication of pinned results | Constellation Insights controller |
| Component selection, analysis and interpretation | Scientist |

**One hierarchy.** The deployment declares which assets the application needs. Huron owns
the registered hierarchy. A catalog can include a file collection, an Icechunk repository
and an Iceberg table. Label equivalent representations only with evidence of equivalence.
Link a calibration, merge or summary to its specific inputs as a new result.

**Current integration boundary.** Huron's M13.2 work records local claims. Remote hierarchy
operations and direct access are separate milestones. For the rehearsal, have the lakehouse
operator provision isolated Polaris targets. Once Huron supports each operation, route it
through Huron alone. Discovery, notebook execution and site startup never provision resources.

Bind the Huron catalog before its direct child namespaces. Record the organization and catalog
IDs, Polaris deployment, realm, native catalog, ordered namespace components, asset kind,
registration identity and binding revision. Use the current binding tag on changes. A local
claim starts unverified. Require independent identity evidence before using a binding, including
after a timeout or replacement. Request scoped credentials from Polaris for data operations.
Keep Huron's metadata reader, the provisioner and the data writer separate.

**Placement by kind**

| Kind | Placement | Purpose |
| --- | --- | --- |
| Original files | Keep existing Huron file collections with the storage owner on the configured filesystem or retain an upstream URI and version | Byte-for-byte originals when required. A file collection has its own lifecycle |
| Icechunk repository | `s3://constellation-insights/noaa/constellation-goes-r/goes-19/` | Native arrays, calibrated measurements and derived arrays |
| Optional Iceberg table | `s3://constellation-insights/phenomenologies/lightning/storm-index/` | A queryable event index built from a pinned Icechunk result when a SQL consumer needs it |

Use one catalog prefix per provider or local producer. Each repository or table gets a distinct
registered location. Iceberg tables are siblings of repositories, never children. Initially
ship only Icechunk. When the original file must be kept, prefer a Huron file collection on
an approved filesystem. Record the storage owner's file snapshot and byte checksum in the
array provenance. A Huron metadata revision alone cannot identify the bytes. Without a file
collection, capture responses needed for replay as byte arrays plus an index in a restricted
repository. Avoid retaining the same payload twice. Keep file collections outside this bucket. A future
object-backed file collection would require an explicit storage binding and its own disjoint
location. Never put loose files under a repository or table.

This puts the isolation and recovery boundary at the organization. A bucket per catalog would
multiply provisioning work, and splitting by format would scatter related products. Separate
catalog grants and repository-scoped credentials still apply within the bucket. Apply retention
through the native engines. A bucket expiration rule must never remove live chunks or table files.
Use independent storage for backups.

### Catalogs, namespaces and repositories

For GOES, choose the **NOAA** catalog, open **Constellation GOES-R**, then open **GOES-19**
or **GOES-18**. Each spacecraft has its own Icechunk history. All three levels have stable
lowercase slugs. `constellation-goes-r` is one namespace with the display name
“Constellation GOES-R”.

Huron catalog names are unique across the platform. Use an explicit deployment mapping so
another organization can also collect NOAA data. For example, map the `noaa` alias to a
Huron catalog named `constellation-insights-noaa` with display name **NOAA**, and record its
native Polaris target separately. Keep `noaa/` as the bucket prefix. Resolve each alias in
the active organization and include its immutable identity in pins and cache keys. Reject
an unknown or conflicting mapping before planning writes.

Initially each leaf is a registered Icechunk repository. The three columns below are its
address within the deployment. The local backend mirrors them under its root.

```text
catalog           namespace               Icechunk repository
noaa              constellation-goes-r    goes-19
                                          goes-18
                  constellation-jpss      noaa-20
                  ground                  noaa-swpc
nasa              constellation-jpss      noaa-20
                                          noaa-21
                                          suomi-npp
                  constellation-eos       aqua
usgs              constellation-landsat   landsat-8
                  ground                  usgs-seismic
                                          usgs-volcanoes
iem               ground                  airports
earthscope        ground                  iu-seismographs
celestrak         constellation-goes-r    goes-19
                                          goes-18
phenomenologies   lightning               merged
                                          summaries
                                          storm-cells
                                          storm-density
                                          tags
                  fire                    merged
                                          summaries
                  weather                 merged
                  operations              state
                                          runs
                                          quarantine
                                          raw
                                          releases
```

This is a representative inventory. The loader resolves the full set from enabled declarations
before provisioning. A repository root is `s3://<bucket>/<catalog-alias>/<namespace>/<repository>/`,
for example `s3://constellation-insights/noaa/constellation-goes-r/goes-19/`. Everything below that root
belongs to Icechunk. Groups, arrays and partitions are **logical paths** within a snapshot.
Store operational state only inside registered repositories. Keep loose files, model binaries
and top-level processing directories out of the bucket.
Keep backup targets, build products and preview scratch space outside it.

**Routing rules**

- The source declares its provider slug, which serves as the catalog alias. Keep the publishing program, operator,
  native product ID, version, license and attribution as metadata. NOAA SWPC and NOAA OSPO
  both use `noaa`. An agency display name or a download host cannot change a catalog.
- The platform declaration gives the namespace, repository slug and persistent identity
  (NORAD ID for orbiting satellites, declared ID for other platforms). Resolve each record
  against that identity, including when the primary SWPC spacecraft changes. Treat unknown
  platforms as a validation or quarantine case. Split multi-platform deliveries before writing.
- [NASA FIRMS](sources/nasa_firms/source.toml) detections from NOAA-20 belong under
  `nasa/constellation-jpss/noaa-20`. NOAA deliveries for that spacecraft belong under
  `noaa/constellation-jpss/noaa-20`. Looking up NORAD 43013 finds both. Keep one copy of each
  source product. CelesTrak elements likewise belong to `celestrak`.
- Use an instrument and product slug inside the repository. Distinguish GLM files actually
  read from the NOAA delivery inventory, and the two USGS earthquake feeds from one another.
  Spacecraft-wide data uses a platform group. Ground networks and L1 platforms use declared
  namespaces such as `ground` and `l1`.
- A dataset ID is its repository address plus its group path. A variable name selects one
  ArrayFrame within it. Partitions, snapshots, display names and deployment settings are
  separate from dataset identity. Reject duplicate or overlapping output paths.

### Single-platform products

Use scientific names for the groups and keep the medallion terms as a description of processing.
A provider level such as `L2` describes the incoming product. NOAA's `GLM-L2-LCFA` belongs
in the `original` group even though NOAA has already processed it.

| Tier | Scientific group | Contents in `noaa/constellation-goes-r/goes-19` |
| --- | --- | --- |
| Bronze | `original` | `original/glm/lcfa/flashes`, native variables, identifiers and quality flags. `original/glm/lcfa/files` records granule coverage |
| Silver | `harmonized` | `harmonized/glm/flashes`, observed times in UTC, common units, stable keys and quality masks |
| Gold | `derived` | `derived/glm/flash-rate`, good flashes per observed minute with exposure and missing coverage |

Use Huron's original, calibrated and derived processing terms where they apply. Reserve
`calibrated` for an actual calibration with a named procedure, coefficients and uncertainty.
A unit conversion or merge alone is harmonization. Both are silver operations. Preserve any
calibration already performed by the provider in the source metadata.

Give GOES-18 the same groups. This lets a scientist open one satellite snapshot and compare a
measurement with a derived value. Store the exact input snapshot and transformation for each
output, even when both groups share a repository. Derive only from changed **input groups**.
A commit to `derived` must never make its own source look new.

One repository is one commit and credential boundary. Keep the source and derived groups
together when the provider, platform and write authority are the same. An independent study,
including one that happens to use a single satellite, belongs in the study's namespace.
A change of model or a new merge must never rewrite a provider's measurements.

### ArrayFrames

An **ArrayFrame** describes one named array. A dataset is a group of ArrayFrames sharing
coordinates. Use Zarr v3 arrays in Icechunk, with the dimensions and coordinate relationships
recorded on disk. A caller can read a slice of one variable together with its coordinates
without loading unrelated variables or a pandas table.

```text
noaa/constellation-goes-r/goes-19  [repository]
  harmonized/glm/flashes           [dataset]
    2026-12-18                     [partition]
      time(obs)                    UTC, microseconds since 1970-01-01
      lat(obs), lon(obs)           degrees_north, degrees_east
      granule_id(obs), flash_id(obs), observation_id(obs)
      energy(obs)                  fJ, coordinates = "time lat lon observation_id"
      area(obs)                    km²
      duration(obs)                s
      quality(obs), counted(obs)   original flag and derived inclusion mask
```

- **Each array** declares a name, dtype, ordered dimension names, shape, coordinate bindings,
  units where applicable, missing-value encoding, attributes and chunk shape. Store shared
  coordinates once per compatible group. Preserve scalar coordinates, auxiliary coordinates,
  flags and multidimensional coordinates. Indicate the reference frame and grid mapping where
  applicable. Validate dimension lengths and coordinate references on commit.
- **Original arrays** retain the declared native fields, dimensions, values, units, encoding
  and flags before scientific filtering. Keep product and granule identity, native variable
  names, acquisition bounds, provider revision and collection time. Preserve the original
  indexing when combining files, including offsets for variable-length records. Record the
  mapping from a harmonized observation back to its source element. Document exclusions per
  product. Array preservation does not promise a byte-identical copy of each transport file.
- **Harmonization** handles conversions such as joules to femtojoules, seconds to UTC
  timestamps and first/last times to duration. Preserve both X-ray bands, low-confidence
  fires and the values needed for orbital calculations at source. Mask questionable pixels
  and document the reason downstream. A file with zero flashes still contributes coverage.
- **Scientific fields** follow the existing [CF-1.11 conventions](src/constellation_data/storage/contract.py)
  where applicable. Use `standard_name` for recognized quantities, `long_name` for human
  descriptions, and explicit units, calendar, datum and coordinate conventions. Keep Earth,
  solar and in-situ frames distinct. Use the provider's level and version as provenance.
- **Shapes** include irregular `energy(obs)`, a regular `flux(time, band)` when the data
  supports that grid, Earth `value(time, lat, lon)` and solar `value(time, hpy, hpx)`.
  Retain native projections and swaths, including `lat(y, x)` and `lon(y, x)`.
  Use the declared dimension names for every array rank.
- **Read contract** exposes the array, dims, coords and attrs directly. Adapt one ArrayFrame
  to an xarray DataArray and a group to an xarray Dataset. Check a slice through the array
  reader, xarray and the lakehouse inspector against the same pinned snapshot.

### Merged datasets and model results

Use `phenomenologies` as the producing catalog for work we combine or publish ourselves. Each
phenomenology is a namespace. Group outputs by what must be committed, read and rebuilt
together. The lightning example uses these repositories.

| Repository | Tier | Groups and purpose |
| --- | --- | --- |
| `phenomenologies/lightning/merged` | Silver | `flashes`, `coverage` and `lineage` for both satellites, with stable IDs, overlap policy and provenance |
| `phenomenologies/lightning/summaries` | Gold | `hourly`, `classes` and `strongest` for pages. All three identify the same merged input for each day |
| `phenomenologies/lightning/storm-cells` | Gold | One detector family. Event records, cluster assignments, membership, scores and run metadata move together |
| `phenomenologies/lightning/storm-density` | Gold | An independent detector family with the same output contract. Rebuilding it cannot replace the cells result |
| `phenomenologies/lightning/tags` | Reviewed selections | Human annotations with authorship, evidence and links to the inputs or model results |

The catalog alias `phenomenologies` maps to a Huron catalog such as
`constellation-insights-phenomenologies`. The **Models** view can offer results from
sibling repositories such as `storm-cells` and `storm-density` inside the
`lightning` namespace alongside notebook calculations.

A simple measurement mask can run on the pinned input. A separately published transform
can have its own repository, for example `phenomenologies/lightning/flash-quality`.

Keep groups that share a release together. Split repositories when a model needs independent
versions, permissions or a separate rebuild. A new parameter set, day or event is data within
a repository. It does not require a new catalog or repository. Create a merged dataset only
when a study needs one. A study can also read several pinned datasets directly.

**Consistent reads.** Pin every input by full repository address and snapshot. Record the
partition stamps, selection, code, parameters and input versions alongside each output.
Icechunk commits are independent across repositories. After all dependencies agree, commit
one manifest of their exact snapshots to `phenomenologies/operations/releases`. Publish per page or
study so a delayed model cannot block unrelated pages. Pages, notebooks, exports and replays
open that manifest. Never assemble a published comparison from several moving branch heads.

### History after a fresh start

- Begin with empty histories, ledgers, leases, download counters and caches. A new store
  generation distinguishes its snapshots and links from every earlier development run.
  Preserve provider observation time separately from ingestion time. Backfilling an old day
  today cannot establish which revisions were visible on that day.
- Keep each source revision, its `_seen` time, and the reason and time it was superseded,
  moved or withdrawn. Retain late arrivals. A source commit preserves displaced values and
  records replacements together. `as_of` reconstructs knowledge since this generation began.
  Keep original granules versioned alongside their arrays. Computed groups can be rebuilt
  from recorded inputs while they remain available.
- Reject age limits on source observations. Validate that every displaced source element has
  a retained version, including an overwrite paired with an append. A row-count check alone
  missed this in the prototype. Derived writes are confined to their declared output groups.
  Apply protection at the writer because repository-wide deletion controls also affect
  co-located derived arrays.
- Keep run state, quarantine records and optional raw responses in registered repositories
  under `phenomenologies/operations`. Strip credentials from captured metadata. Never run maintenance
  against pre-reset stores. Within the new system only unreferenced snapshots and unreachable
  objects may expire. Preserve published pins, study inputs and active readers.
- Backups remain optional. When enabled, copy changed objects and the catalog inventory daily
  to independent storage. Keep 30 daily states and one per month. Restore to a fresh target
  and verify the manifest and arrays. `status` reports disabled backups and fails on a failed
  configured backup. Development can rebuild from providers with gaps clearly marked.

### Polaris and the development reset

1. **Inventory before provisioning.** The sibling lakehouse bootstrap currently defaults to
   the entire bucket as both the catalog base and its allowed location. The local Polaris
   fork rejects overlapping catalog roots by default. Inspect actual registrations, other
   applications and bucket prefixes first. Use the new organization bucket so unrelated
   demo catalogs can stay where they are. Refuse a whole-bucket registration on the new bucket.
2. **Scope catalogs.** Set both base and allowed locations to `s3://<bucket>/<catalog-alias>/`.
   Provision namespaces, registrations and catalog roles from the resolved inventory. Check
   native name collisions across organizations and use explicit bindings where names differ.
   Verify identity, location and type on retry. Never adopt a registration by name. Update the Explorer
   catalog list, Airflow and Hub clients. Use the full address for URLs, caches, credentials,
   pins and validation. Replace the current single catalog, namespace and repository prefix
   with explicit routing for each declared destination.
3. **Scope access.** Deployment creates registrations. The controller reads and writes its
   declared repositories. The site, scientists and previews read their allowed inputs and
   release manifests. Keep operational state, raw and quarantine data private. Test grants
   per catalog, including access to two equally named spacecraft in different catalogs.
4. **Switch once.** After the [lightning rehearsal](#phase-5-lightning-rehearsal), stop and
   drain all existing application jobs and retire their schedules. Deploy the new server and
   single controller against fresh registrations in the active development stack. Re-fetch
   a specified UTC interval where the provider permits it. Mark unavailable coverage explicitly.
5. **Separate disposal from startup.** Reusing the stack does not require importing the current
   Atlas, snapshots, tags, cursor state or historical weeks. List the exact registrations
   and objects owned by this application in any proposed cleanup. Removing a registration and
   deleting data are separate operations. Only perform destructive cleanup on explicit instruction,
   without touching other lakehouse workloads. Never clear the bucket on startup.

## One loader and one workflow controller

The loader reads all project declarations into one checked object, with the standard library only.
It replaces `catalog.py`, `registry.py`, `declare.py` and the loading half of `products.py`.
Each key is described once, in a table that both validates files and produces the documentation.

The four functions in `controller.py` are `graph`, `plan`, `execute` and `run`.

| Kind of task | One for each | Due when |
| --- | --- | --- |
| `collect` | Source | Its time has come, or its last run was cut off |
| `repair` | Source that can be asked for past hours | Every six hours, and once more after a week |
| `derive` | Silver or gold dataset | An input partition, its code or its declaration changed |
| `events` | Declared detector or tag set | Its input, model, parameters or tags changed |
| `release` | Page or study | All its selected outputs agree on their inputs and the manifest has changed |
| `maintain` | New repository | Daily, limited to objects and snapshots eligible under [history](#history-after-a-fresh-start) |
| `backup` | Deployment | Daily, only if `[backup]` is set |

```sh
constellation-insights plan                  # what is due, and why
constellation-insights run                   # all of it, four tasks at a time
constellation-insights run --follow          # keep going as a service
constellation-insights run derive:phenomenologies/fire/summaries/hourly
constellation-insights run collect:noaa_glm --from 2026-12-01 --to 2026-12-08    # fetch a past period
constellation-insights status                # fails when a feed is close to losing data
```

**One DAG replaces six.** Every five minutes Airflow starts one pod that runs
`constellation-insights run --jobs 4`, then `constellation-insights status`. The same commands
work on a laptop. Airflow shows one task. Use `constellation-insights status` and
`phenomenologies/operations/runs` for details by source.

### Rules the controller must follow

These are implementation requirements. The last column records evidence from earlier local
prototypes. Repeat the tests on the organization layout before deploying.

| Rule | Why | State |
| --- | --- | --- |
| 1. **Plan from committed data.** Commit the input and code versions together with each result | Replanning handles a crash, a late file or a new version | Held |
| 2. **Let Icechunk combine commits.** If it refuses, redo the merge on the new data. Local folders also need a file lock | Without the lock, 6 of 240 confirmed writes were lost | Held |
| 3. **Spawn processes, never fork** | Icechunk hangs in a forked process | Held |
| 4. **Store rows first, then the list of files read** | A crash may read a file twice, never skip it | Held |
| 5. **Charge a killed run for what it downloaded,** and try again at the next tick. After three kills in a row, wait the normal interval | One trial lost 69,000 flashes, because the retry came after the feed had dropped them | Held locally. On object storage a lost pod still blocks its source for up to an hour |
| 6. **A task that comes up again with unchanged inputs is an error** | A missing day made `run` go on forever | Held |
| 7. **A rebuild with new columns is one commit.** Until it lands, the old dataset stays and what depends on it waits | Half-built input emptied what was made from it | Held on small datasets |
| 8. **Keep stored identities stable within a generation.** Check declarations against the stores before each release and run. Block computation on unidentified rows | Renaming a satellite emptied silver and gold | Simultaneous renames of a source and its silver output went undetected |
| 9. **Switched off means not collected.** `enabled = false` keeps the stored rows readable, and is also how a source is retired | Switching off a satellite removed it from silver | Held |
| 10. **Large withdrawals need proof.** If a list lacks more than 10 rows and a fifth of its period, withdraw them only when the next list lacks them too | Half an answer withdrew half the rows | Gap for lists that move on. A fix was tried and worked |
| 11. **Do not trust the clock.** Ignore a next run further ahead than possible, and report stamps from the future | A clock that was ahead stopped a source | Held. `as_of` stays wrong for rows stored with a wrong clock |
| 12. **A damaged state file stops only its own task,** also when it is valid JSON with a senseless value | One bad file stopped all planning | Gap for senseless values |
| 13. **For a key without time, honor provider revision order first. Recompute its partition when a day changes** | One earthquake was stored on two days | Wrong in 2 of 12 random orders. A fix was tried and worked |
| 14. **Check dated sources again** after one day and after seven | Files are sometimes published days late | Held in our own tests. Not attacked |
| 15. **Feeds that forget declare `reach`,** such as `"24h"`. `status` fails once half of it has passed without a collection | Otherwise the loss goes unnoticed | Held in our own tests. Not attacked |
| 16. **`run` ignores only network errors and refusals by a provider.** A fault in our own adapter fails at once | Our own bug looked like a provider's problem for a day | Gap |

Close the known gaps before enabling the affected workflows. Verify update, withdrawal and
reappearance in both directions across midnight and month boundaries. Apply rule 8 to fully
qualified addresses. A disabled dependency can still back a historical study within the same
generation. `status` runs on a timer outside Airflow as well.

**Budget and coverage.** Start GLM with both spacecraft and no `minutes` restriction.
Budget about 2.5 GB per day against an estimated 1.8 GB for live downloads. Reserve capacity
for the remaining live polls and repairs before scheduling historical requests. At most
0.7 GB/day remains before retries and repairs. Backfilling a full historical day into an empty
store may need several days of spare capacity. Resume with per-granule checkpoints across
UTC resets. Keep download accounting for interrupted work. Commit all destination arrays
before advancing the source ledger, ETag or cursor. Retry a partial multi-repository delivery
idempotently. Distinguish zero flashes from missing files per satellite and hour.

## Derived datasets

One file each, in the folder of the phenomenology. The kinds are `merge`, `hourly`, `strongest`,
`classes`, `series` and `scores`. `python` runs the script beside the file.

```toml
# phenomenologies/fire/datasets/hourly.toml
output = "phenomenologies/fire/summaries/hourly"
title = "Fire detections per hour, satellite and degree"
version = "1.0.0"
description = "Count, total, lowest and highest power in each cell of one degree."
kind = "hourly"
frame = "earth"
key = ["platform", "time", "lat", "lon", "band"]
primary = "total"
sampling = { design = "complete" }

[inputs]
rows = "phenomenologies/fire/merged/detections"

[parameters]
value = "frp"
cell = 1.0
limits = [10, 100]        # the limits the page offers

[columns]
time = {}
platform = {}
lat = {}
lon = {}
elevation = { missing = true, datum = "unspecified" }
count = { type = "int64", units = "1", name = "Detections" }
total = { units = "MW", name = "Summed power" }
band = { type = "int64", units = "1", name = "Number of limits that its rows reach" }
lowest = { units = "MW", name = "Lowest power" }
highest = { units = "MW", name = "Highest power" }
```

- Declare input selectors over provider, constellation, instrument and product. Expand to
  typed dataset references at validation. Include the resolved set and versions in provenance.
  Adding or disabling a member invalidates dependent outputs when the input set changes.
- Each calculated variable declares dtype, dimensions, coordinates, units and missing values.
  Resolve named inputs and sort observations by time and stable key for deterministic work.
- Version scripts, model weights, libraries and parameters. Declare every input, including
  calibration data, so the controller can determine what is stale. Keep script execution
  isolated and reject undeclared dependencies.
- Reuse the six equivalent calculations from the algorithm trial. For the seven sensitive to
  thinning or filling gaps, define the scientific population and coverage explicitly and test
  against full input. Replace `storm_detection` with the first event model. Keep anomaly
  scores available independently of any threshold.

## Events and replays

An event kind sets the common meaning, member schema and replay context. A model decides
which observations belong to each event. A model may expose a measurement transform, event
tagging or both through separately named outputs. Keep the event kind independent of any one
algorithm.

```toml
# phenomenologies/lightning/phenomenology.toml, excerpt
[reads.flashes]
rows = "phenomenologies/lightning/merged/flashes"
summaries = ["phenomenologies/lightning/summaries/hourly", "phenomenologies/lightning/summaries/classes", "phenomenologies/lightning/summaries/strongest"]

[explorer]
measurements = "flashes"
measurement_default = "quality"
events = ["storm"]
event_default = "cells"
```

```toml
# phenomenologies/lightning/models/quality.toml
title = "Quality screened"
version = "1.0.0"
kind = "measurement"
input = "flashes"
where = [["counted", "==", true]]
```

```toml
# phenomenologies/lightning/events/storm.toml
title = "Candidate thunderstorm"
from = "flashes"
score = { stat = "count", name = "Flashes", unit = "1" }

[[context]]
dataset = "phenomenologies/weather/merged/reports"
optional = true
title = "Nearby stations"
margin = 1.0
value = "temperature"

[replay]
tail = "15m"
value = "energy"
```

```toml
# phenomenologies/lightning/models/cells.toml
title = "Connected cells"
version = "1.0.0"
kind = "event"
event = "storm"
measurement_model = "quality"
output = "phenomenologies/lightning/storm-cells"

[detector]
kind = "cells"
cell = 0.1
step = "20m"
core = 10
gap = "1h"
min_rows = 100
```

The loader discovers eligible models by kind, declared input and event type. The built-in
`all` measurement option is the unfiltered merged population. A second `density.toml` with
its own script, version and `phenomenologies/lightning/storm-density` output appears automatically
without a notebook or JavaScript edit. Treat the example parameters as experimental.
Review the two-satellite overlap rule, faulty-pixel mask and model thresholds against
full-hour observations before describing candidates as validated storms.

**Custom model interface.** Put a Python implementation beside its declaration. Use the same
function in a notebook experiment, a fixture test and a scheduled run.

| Entry point | Result checked by the framework |
| --- | --- |
| `transform(measurements, parameters)` | A boolean mask aligned to the observation dimension or named ArrayFrames with a mapping to input IDs |
| `detect(measurements, parameters)` | Events, membership and optional scores or clusters. Every member references an input observation and an emitted event |

The framework resolves pinned inputs, applies the selected measurement model before detection,
and handles storage and run identity. Validate units, shapes, duplicate IDs and dangling
memberships before publication. A model declares any required time margin so a storm crossing
midnight is evaluated with its neighbors. Test that clipping the result to the requested
interval agrees with the corresponding portion of a longer run.

| Detector | Groups rows by | Used for |
| --- | --- | --- |
| `each` | One event per row | Earthquakes |
| `runs` | Following a group until it pauses | Flares, volcano alerts, anomalies |
| `cells` | Busy cells that touch in space and time | Storms, fires |
| `files` | One file per event | Tags by hand |

- **Identity.** A model run records its model ID, version, code and artifact digests, parameters,
  random seed if needed, measurement model, exact inputs, interval and coverage. Equal inputs
  and settings must reproduce the same scientific output regardless of arrival order.
  Distinguish retry attempts from scientific runs.
- **Results.** Commit run metadata, event records, clusters, membership and scores as a unit.
  A membership links a run and event to a stable observation ID and its revision. A model may
  group flashes into clusters and link several clusters to a storm. Keep confidence and
  unassigned observations explicit. Multiple models can disagree without overwriting labels.
- **Replays.** Address the exact run and event. Resolve members by ID, never by bounding box
  or list position. Keep the referenced rows or their pinned inputs for retained runs.
  Corrections produce a new run. Record related events for splits, merges or withdrawals.
  Display any newer assignment separately. A replay uses the recorded members and pinned
  context, with missing coverage shaded. Independent bursts six days apart must stay separate
  even with uninterrupted files.
- **Human tags.** Reviewed files under `events/tags/` specify their input, expected count,
  membership digest and author. Store these selections separately from detector outputs.
- **One player** supplies the clock, tracks, map and time controls. A phenomenology may
  replace the drawing, as for the solar disk.

```python
page = ci.page("lightning", window="6h", measurement_model="quality")
storms = page.events("storm", model="cells", least=1000)
if len(storms):
    storm = page.event(storms.id[0], run=storms.run)
    members = storm.members()
    player = page.replay(storm)
```

Use `/e/<run>/<event>/` for replays and `/api/events/<kind>` with explicit model and run
selection for lists. Store the model alongside the run in links. Never substitute another
model when the selected run is unavailable.

## Pages and notebooks

### The manifest

`phenomenology.toml` describes the default page. The proposed fire manifest follows.

```toml
# phenomenologies/fire/phenomenology.toml
title = "Fire & Thermal Anomalies"
icon = "flame"
accent = "#ff985d"
order = 30
summary = "Explore detections from every fire satellite and compare radiative power."
eyebrow = "NASA FIRMS / VIIRS and MODIS"
window = "7d"
windows = ["24h", "7d", "30d"]
caveats = ["Cloud and swath gaps are not recorded."]

[reads.detections]
rows = "phenomenologies/fire/merged/detections"
rows_up_to = "24h"               # longer windows are answered from the summaries
summaries = ["phenomenologies/fire/summaries/classes", "phenomenologies/fire/summaries/hourly", "phenomenologies/fire/summaries/strongest"]

[[metric]]
id = "detections"
label = "Detections"
stat = "count"

[[metric]]
id = "highest_power"
label = "Highest power"
stat = "max"
field = "frp"
unit = "MW"

[[metric]]
id = "median_power"
label = "Median power"
stat = "median"
field = "frp"
unit = "MW"

[[metric]]                       # optional
id = "newest"
label = "Newest"
stat = "age"
unit = "h"

[[filter]]
id = "power"
label = "Minimum power"
field = "frp"
op = ">="
options = ["all", 10, 100]       # each numeric threshold must be a summary edge
default = "all"
words = "{v} MW and above"

[list]
sort = "-frp"
value = "frp"
text = "platform"

[map]
color = "frp"
size = "frp"

[record]
fields = ["frp", "time", "platform", "confidence", "daynight", "lat", "lon"]

[[panel]]
id = "power"
kind = "hist"
title = "Radiative power"
x = "frp"
bin = 0.25                       # decades
xscale = "log"

[[panel]]
id = "peaks"
kind = "series"
title = "Strongest detection"
y = "frp"
reduce = "max"
every = "6h"
width = 2
```

A panel in TOML and a component in Python are the same function with the same arguments. Wrong
keys, columns and units are reported before anything is drawn. A small dataset can use
`scenes = "phenomenologies/fire/merged/scenes"` in the `[reads]` table.

### Rows and summaries

The sampled 30-day trial used 20 minutes of lightning per hour. Reading its 7.9 million
flashes took 6 seconds and 1.7 GB. Use summaries for long windows and retest on full hours.

1. **The window decides.** Use rows up to `rows_up_to` and summaries for complete interior
   hours above it. For an arbitrary UTC range `[start, end)`, recompute any partial boundary
   hours from the matching pinned silver data. Never round a user's selection. Fire starts
   at a 24-hour threshold. Measure lightning at six and 24 hours on full coverage.
2. **Right, a range, or refused.** Counts, highest values and bars are exact. A median over
   a summary window is a range, such as 5.01 to 5.62 MW. Anything gold cannot answer is refused,
   with a sentence that names the window to choose.
3. **Three summaries per hour and satellite.** Use `classes` for the histogram, `hourly` for
   one-degree cells and `strongest` for the 100 highest rows.
4. **Limits are declared.** `classes` is always exact at 1, 10 and 100, `hourly` only at its
   `limits`. For 12 MW, add it to `edges` in `classes` and to `limits` in `hourly`. A filter on
   day or night needs that column as a label in all three.
5. **`page.read` returns a pinned dataset handle.** Components request statistics for the
   current selection. For bounded reads, `flashes.array("energy")` returns one ArrayFrame
   and `flashes.frame()` returns a DataFrame of aligned observations. Offer a smaller window
   if the request exceeds the read budget. `flashes.hourly()` uses rows or compatible summaries.
6. **Every filter applies to every panel,** including a default one, or the panel says why not.
   The prototype dropped a filter silently in three cases. `validate` has to test this by
   building each page on made-up rows, for every window and filter choice.
7. **Gold must match silver.** Recompute up to two late days from pinned inputs within the
   read budget. Otherwise keep the last consistent release visible and show that an update
   is pending.
8. **Model and population must match.** Each summary identifies the measurement model,
   inputs, units and eligible population. If no compatible summary exists, offer a supported
   window or a bounded exact read. Array reads always return original-resolution values of
   the selected dataset. Never present bins, sampled marks or an unrelated model as a full array.
9. **Coverage travels with the answer.** Show observed duration, gaps, masks and overlap
   handling. Preserve the choice of model on window changes.

The fire and lightning prototypes compared millions of values with direct counts, using
whole-hour windows. Retest partial hours, poles, missing values, negative measurements, 0.1°
cells, list filters and combinations of models on the new storage layout.

### Reactive notebooks

[The notebook facade](#notebook-facade) opens a pinned page by default. Opt into refresh
with these two marimo cells. A refresh replaces the complete selection coherently.

```python
import constellation_insights as ci

current, live = ci.follow("lightning")
live
```

```python
page = current()
view = page.show()
view
```

### Studio views

Follow the [native Studio design](#native-marimo-studio-views) for hosted
phenomenologies. The optional science preview can render a declared page without
a kernel. It has its own server. Each Studio project binds the notebook's named
outputs using stable names, independent of their display labels.

```html
<marimo-output value="observations_view"></marimo-output>
```

Keep the pinned Studio version and validate each study against its notebook.
Check that the same selection gives the same counts in Observations, Briefing
and Bulletin.

### Adding something

| Command | Creates |
| --- | --- |
| `constellation-insights new phenomenology quakes --reads phenomenologies/earthquake/merged/events` | Page and optional analysis starter |
| `constellation-insights new model lightning density --event storm` | Detector declaration, script and a small example with expected membership |
| `constellation-insights new view quakes bulletin` | A Studio view with one section per panel |
| `constellation-insights new source tide_gauges <url>` | A source with one request |
| `constellation-insights new notebook hot_spots fire_study.py` | A contributed study |

### Sharing and editable notebooks

**Share** serializes a selection with an absolute UTC interval, release manifest ID,
measurement and event model versions, run, filters, sidebar section, selected observation
or event, and active controls. Use stable observation IDs. Respect access checks whenever a
link opens. Expired pins must show an explicit choice to use current data for the period.
A reset invalidates prior links. Never silently show a different selection.

**Open in an editable notebook** downloads a `.py` file that reconstructs the selection.
Keep credentials out of generated code. Run with `uv run marimo edit` or upload to MarimoHub.
Provide a runtime image with the project's Python, marimo and Constellation Insights versions.
Later add `/notebooks/new?from=<path>` to MarimoHub. A study contributed by merge request is
served at `/n/<id>/` once merged.

## One deployment file

The following proposed sections would sit beside `[app]` in the same file.
Today `ci.project()` can select preview pages with `[deploy].phenomenologies`.
Only `[[app.pages]]` controls the hosted notebook menu.

Keep daily configuration short. Connection settings and physical bucket assignments belong
to the deployment. The science tree refers to logical products and bindings.

```toml
# constellation-insights.toml
[deploy]
organization = "constellation-insights"
phenomenologies = ["lightning"]
constellations = ["goes-r"]
health = true

[storage]
backend = "polaris"
read_workers = 16

# Optional for a restricted deployment. Omit to include all enabled members.
[deploy.satellites]
goes-r = ["goes-19", "goes-18"]

# Optional backup target, separate from the lakehouse.
# [backup]
# to = "/mnt/backup/constellation-insights"
# keep_days = 30
```

- Omit a list to use enabled declarations. A member allowlist narrows the family. An explicit
  disable wins. Resolve the full dependency tree including contextual data, orbits and health.
  Show required ground feeds and cross-catalog reads. Report a conflict if a required input is
  disabled. Omit optional context with a visible notice.
- Settings resolve from environment, then file, then defaults. Use `CONSTELLATION_INSIGHTS_CONFIG`
  to select a file. Otherwise look for the nearest `constellation-insights.toml` starting in the
  working directory and searching its parents, then use the checkout's file. Log the file
  used. Keep keys outside declarations. Support an explicit local backend and local root.
- Keep previews and local studies out of shared write targets. A deployment has a single
  writer authority for each shared output. Refuse replacement by a narrower dataset unless
  it is explicitly redefined as a new product. Validate organization and catalog bindings
  before writes.

## Deployment, checks and previews

Build one image from the reviewed commit for pages and Airflow, including adapters and
declarations. Use `constellation-insights run --follow` and `ci app`
locally. Use the chart and single DAG on the active kind lakehouse. OpenShift uses another
set of values.

1. After the GitLab migration, run lint, Python, Node, declaration, page, documentation,
   chart and image checks without secrets in merge requests. Require a single `ready` result.
2. Show changes in spacecraft, requests, destinations, grants needed, array shapes,
   measurement populations and models. Report quota changes and new hosts.
3. Preview reviewed changes against pinned read-only inputs. A preview can collect into its
   private storage once. Run no production schedules. Forks receive checks only.
4. Release the same image to site and controller. Drain the previous writer before activating
   its successor. Check readiness, published views and a real collection cycle.
5. **Recovery.** Roll back an image only when its reader and writer have been tested against
   the current store. For breaking changes in development, stop jobs, correct the release
   or provision a fresh generation and re-fetch. Never depend on an older writer accepting
   a newer schema.

## Documentation

One Astro Starlight site in `website/`, served by the application at `/docs/`. Its version is
therefore the version that is running, also in a preview.

| Section | Pages |
| --- | --- |
| Start | Introduction, quick start, using the application |
| In a notebook | Plots and components, replays and events, analysis, sharing, MarimoHub |
| Add | Phenomenology, notebook, Studio view, constellation, source, dataset, model, event kind, tag |
| Declaration files | Generate a page each for source, constellation, satellite, instrument, phenomenology, dataset, model, event kind, tag, Studio view, `constellation-insights.toml` and notebook header |
| Look up | Components, commands, environment variables, sources, constellations, pages |
| How it works | Architecture, Huron and Polaris, ArrayFrames, tiers, controller, models, events |
| Operate | Where and how to deploy, merge requests and previews, lakehouse and Airflow, backup and restore, troubleshooting |

- **The reference cannot drift.** It is printed from the tables the loader checks with. A key
  without a meaning or an example fails the build, and so does a file type without a page.
- **Examples run** in the tests, in a temporary copy with the bundled data.
- Document both the short examples and the complete expanded configuration. Include a guide
  from a blank notebook to a saved comparison of two storm models. Update those pages and
  examples in the same merge request as the code.

## Performance

The prototype ran on a 32-core desktop. Repeating real days supplied 2.8 million fire
detections and 7.9 million flashes over 30 days. Times are the median of five initial page
builds in fresh processes, in milliseconds. RustFS held the data in memory. A proxy added
latency in each direction, so a 2 ms delay added at least 4 ms to a request.

| Page | Requests | Same machine | 2 ms away | 10 ms away |
| --- | --- | --- | --- | --- |
| Lightning, 24 hours, from rows | 220 | 295 | 462 | 950 |
| Fire, 7 days, from rows | 333 | 690 | 869 | 1,388 |
| Fire, 30 days, gold in daily partitions | 1,417 | 1,050 | 2,823 | 8,971 |
| Lightning, 30 days, gold in daily partitions | 1,450 | 953 | 2,772 | 9,099 |
| **Fire, 7 days, gold in monthly partitions** | 84 | 168 | 223 | 415 |
| **Fire, 30 days, gold in monthly partitions** | 127 | 345 | 390 | 584 |
| **Lightning, 30 days, gold in monthly partitions** | 123 | 263 | 310 | 508 |

The last three rows used 64 parallel column reads locally and for seven-day windows,
and 16 for remote 30-day windows. In that last case 16 was as fast as 64.
Start with 16 and remeasure on the new layout.

| Also measured, on local storage | Result |
| --- | --- |
| Page data sent | At most 0.70 MB, or 0.23 MB compressed. The first design sent 39.7 MB for fire, 109.5 MB for lightning |
| 30 days from rows | Fire 2.7 s, lightning 6.0 s and 1.7 GB of memory |
| Prototype controller with nothing due | 1.0 s |
| Prototype controller with one hour of new rows | 14 s with four jobs. One job took 1.8 times as long in an earlier test |
| Finding an event by its id | 44 ms |
| Comparing declarations with the stores | 0.09 s for 98 datasets |

**Monthly partition costs.** The hourly rewrite for one subject grew from 0.5–0.6 s to
0.9 s locally and from 4.4 s to 6 s with 10 ms of latency. Each rewrite added about 4 MB.
Retaining two days of superseded snapshots would cost about 190 MB per subject.

**Lightning was measured with 20 minutes an hour.** Full hours bring three times the rows. By
estimate, the 24-hour page then needs about 0.7 s, and a filter change about 0.3 s, which is over
its limit of 0.2 s. Phase 5 measures it. If that holds, rows serve a new 6-hour window, and 24
hours come from the summaries.

**Outstanding measurements.** Measure Polaris overhead, network and disk storage, concurrent
readers and rewrites at the end of a long month. The monthly layout was tested in isolation.
The full test suite and integrated prototype still need to exercise it.

### Design rules

1. **Count all eligible rows.** Limit the list, map and scatter plots to 5,000 marks each.
2. **Cache built views** by authorization scope, release, page and complete selection. One request builds a missing
   view while the others wait.
3. **Cache decoded rows.** Filters a reader can change are applied after this cache.
4. **One server process,** so the caches are shared.
5. **Build default views ahead,** before readers are switched to new data.
6. **Monthly partitions in gold,** with a note for each day, so that only changed days are computed
   again. Start with one chunk per partition for 1-D summary columns. A longer
   chunk was slower and doubled the memory. Trial 16,384 observations per chunk for irregular source arrays. Tile grids according to typical slice sizes.
7. **Read all columns of all partitions at once,** with 16 requests in parallel. Read only named
   columns, send each one once, and keep repositories open between requests.
8. **Work out partition names from the window.** Listing them takes 537 ms after ten years.
9. **Count only changed partitions.** Counting all of them doubles the commit time in a year.
10. **Compare partition stamps** before reading data to identify changed partitions.

### Budgets

| What | Limit | Measured | Checked by |
| --- | --- | --- | --- |
| Default page, first build | 750 ms | lightning 295 ms, fire 168 ms | by hand |
| Any other window, first build | 2 s | at most 345 ms | by hand |
| Any page with the store 10 ms away | 2 s | at most 950 ms, the default page of lightning | by hand |
| Filter change on the server, rows in memory | 200 ms | 27 to 108 ms | by hand |
| Page data | 1.5 MB, 500 kB compressed | 0.70 MB, 0.23 MB | pytest |
| 16 requests for one missing page | one build | one | pytest |
| Page already built, 16 readers | 25 ms | 8 to 14 ms | by hand |
| Drawing 5,000 rows in the browser | 500 ms | 154 to 216 ms | by hand |

The default page is 24 hours for lightning and 7 days for fire. Where nothing else is said, the
store is on the same machine. Times are medians. The last three lines come from the earlier
prototype of the page engine, and 8 to 14 ms is what 95% of requests stayed within.

Treat all timings as baseline measurements of earlier prototypes. Repeat on the revised
layout, including catalog lookups, both models, partial-hour reads, continuous GLM, end of
month rewrites and concurrent readers. Check payload and duplicate-build limits in CI.

The [December 2026 notebook loading measurements](docs/performance.md) separate
outer-page transport, live notebook startup and map readiness, and record the
runtime reuse and asset-delivery improvements for the composed application.

## Science platform phases

The first full-stack science milestone is a scientist opening a lightning notebook from a clean deployment,
choosing a measurement model, comparing storm assignments and sharing a replay. Use the same
loader, writer and renderer that the rest of the system will use. The full-stack rehearsal
precedes the switch. Other phenomenologies follow the working example.

### Phase 0. Establish the development baseline

- Bring the useful prototype fixtures and regression tests into version control. Start
  the documentation site and a local clean-checkout test. Preserve scientific examples while
  removing Findings, story groups and tests for discontinued behavior.
- Keep existing maintenance paused. Inventory the old jobs and resources by owner for
  retirement. Do no maintenance work on their data and build no migration tool.
- Give the new application an empty-store mode and an explicit offline fixture mode.
  Retire the weekly Atlas reader, publisher, bootstrap from samples, old URLs, commands
  and dependent tests as their entry points are replaced. Retain the Atlas renderers
  and the application's Overview route. Keep the running deployment separate
  from the new build until Phase 6.

**Exit.** Local checks run without a live store or private prototype files. Starting the new site
on empty storage reports coverage pending. It writes no data.

### Phase 1. Declarations, packages and author tools

- Implement `constellation-insights.toml` selection and `CONSTELLATION_INSIGHTS_*` overrides.
  Test configuration precedence in the CLI and Python package.
- Preserve the [application package](#package) isolation checks when adding data readers.
  Consolidate declaration loading and derive reference docs from the same field definitions.
- Implement family defaults, member files, product request templates, model and page
  discovery, the deployment selector and `constellation-insights plan --explain`. Generate example
  declarations and show the expanded dependency graph before any network calls.
- Test both positive and negative paths for source routing, disabled platforms, deployment
  restrictions, time windows, model inputs and alias collisions.

**Exit.** Adding GOES-18 to a GOES-19 deployment with the family enabled changes one file.
A test detects the new requests, repository, merged inputs and navigation without changing
the source, page, controller or core. An incompatible payload gives a file-specific error.

### Phase 2. Organization, catalogs and ArrayFrames

- Verify Huron reconciliation when its service is available. Provision isolated Polaris
  catalogs and grants for the rehearsal, preserving the organization boundary. Test
  registration collisions, read-only access, credential refresh and cross-catalog denial.
- Implement the address resolver, writer and readers. Store original GLM observations,
  quality and granule coverage. Test a grid and swath as well as point observations.
  Test a NASA product for a NOAA platform. Check xarray and native coordinate agreement.
- Implement revision and quarantine handling, `as_of`, locking and retries. Validate stored
  identities before each run. Partition high-volume observations daily and smaller groups
  monthly as a starting point. Benchmark the mix of original and derived groups.

**Exit.** A bare organization can be provisioned twice without duplicate registrations.
Round-trip real and generated arrays, including fill values, missing channels and slices.
Check at least 300 generated revision histories against a reference locally and on RustFS.

### Phase 3. Workflow controller and deployable image

- Implement the task graph, collection, resumable backfill, repair, new-store maintenance,
  optional backup and restore, status checks and the single Airflow DAG. Reserve a worker
  and download capacity for live data. Test concurrent workers writing related groups.
- Build the image, chart, readiness and health endpoints and release script. Run on
  scratch storage. Use fixtures for live-only feeds during rehearsal so the current
  deployment remains the only live poller.

**Exit.** One and four workers produce the same arrays. Kill and restart workers during
downloads, multi-satellite writes and ledger updates. Verify recovery, accounting, lease
expiry and operation across midnight. Test backup disabled and a restore to a fresh target.

### Phase 4. Products, models and release manifests

- Implement single-satellite processing, merged flashes and coverage, weather context,
  summary datasets, the model interface, event kinds, membership, tags and release pins.
  Share the same stale-day calculation between pages and scheduled jobs.
- Test the quality screen and two independently versioned storm algorithms against identical
  snapshots. Include late corrections, withdrawals, overlaps, missing files, empty hours,
  continuous observations, storm splits and cross-midnight joins.

**Exit.** Incremental, shuffled and batch runs agree for each model. A second detector adds
results without changing measurements or the first detector. A crash leaves the previous
published selection usable. Changing a derived group never causes an endless rebuild.

### Phase 5. Lightning rehearsal

- Build the common page renderer, notebook facade, right sidebar, browser player and
  shareable selections. Implement supported windows over exact rows and summaries.
  Serve `/p/lightning/` and a pinned event replay without a kernel. Exercise an editable
  notebook and a Studio view from the same selection.
- Run Airflow → Polaris → RustFS → merge → models → page on isolated fresh targets.
  Use full-hour GLM inputs. Measure the default page, model changes, late summaries,
  cache behavior and memory. Decide whether 24 hours uses summaries.
- Compare every answer to an independent calculation, including a seven-day window
  starting at 12:30 UTC, incomplete granule coverage and observations on the boundary.

**Exit.** A scientist can switch models, explain a disagreement, replay the exact members
and reopen the same selection in an editable notebook. Turning a visual filter on and off
does not change stored assignments. Two distant bursts never merge merely because files
arrived continuously. Get scientific review of the masks and detector parameters.

### Phase 6. Switch the development stack

Follow [the development reset](#polaris-and-the-development-reset). Retire the six DAGs
and installer and enable one controller and the new site. Start with the demonstrated
lightning deployment. Fetch current data first and then a bounded historical interval.
Keep external development workloads and the rest of the cluster running.

**Exit.** Only the new controller polls. The site and Airflow report the same commit.
Every requested hour has recorded coverage or an explicit gap. The application can restart
from an empty store and recover with no dependence on any prior system.

### Phase 7. Previews and author experience

Implement isolated previews, the change report, the remaining `constellation-insights new` commands,
notebook generation, stable component IDs and Studio templates. Enforce import and data
access boundaries for custom components. Serve versioned documentation at `/docs/`.

**Exit.** Two previews can add a model or page, run and disappear without modifying shared
data. A new notebook takes only component calls and analysis. All examples run in CI.

### Phase 8. Additional science pages

Build fire, weather and earthquake, then space weather and volcanology. Add the remaining
derived algorithms, satellite positions, custom solar-disk and terrain panels, measurement
and event models, presentations and bulletins. Include state of health and calibration.
Validate each independent deployment and preserve useful scientific features explicitly.

**Exit.** Every enabled page renders on its own. Every panel supports its filters or states
why it cannot. Flares, volcano alerts, earthquakes and storms replay with their context.
No page identifiers are hardcoded in the server, renderer or controller.

### Phase 9. Overview, analysis and release readiness

Connect the application's Overview to the published products and verify replay
and navigation. Build Analysis, offline export, contributed studies and the
MarimoHub runtime. Coordinate the one-click notebook route with MarimoHub.
Verify the Huron links and metadata relationships when its native binding operations are
available. Preserve separate status for an unavailable integration.

**Exit.** A scientist adds a constellation, source, product, model, page and Studio view
without editing `src/`. A shared event opens in MarimoHub and returns as a reviewed study.
Check documentation, accessibility, deployment, recovery and all performance budgets.

## Open decisions

| Decision | Starting recommendation | Resolve by |
| --- | --- | --- |
| Exact original files to retain | Preserve declared native arrays and provenance. Capture bytes for short-lived feeds or explicit reproducibility needs | Phase 2 |
| Polaris targets and proof of identity | Inventory existing native registrations, reserve distinct targets and test identity verification across replacement | Phase 2 |
| Initial historical span | Re-fetch seven days where possible, throttled behind live collection | Phase 5 |
| Second storm detector and overlap policy | Compare connected cells with a density-based method using the same pinned population | Phase 5 |
| Lifetime of shared links | Retain a published snapshot set for at least two days after replacement and keep designated study inputs longer | Phase 5 |
| Extra replay features | Decide whether to include weekly flare playback, volcano exploration without an alert, selectable volcano radius and latest-flash list | Phase 8 |

## Verification

Start with the tests for implemented capabilities. Add each phase's acceptance checks to
the continuing suite. Never require a working copy of the retired system.

```sh
uv run --locked pytest -q
node --test --test-isolation=none tests/*.test.cjs
uv run --locked ruff check
uv run --locked ruff format --check
uv run --locked ci check
uv run --locked constellation-insights validate
```

Include tests in phenomenology folders and `marimo check --strict` on every shipped notebook.
Exercise empty, fixture and fully provisioned targets. From Phase 3 include kill tests, from
Phase 4 a clean rebuild comparison, from Phase 5 browser and timing checks and from Phase 9
a standalone HTML export. Compare the model selection and displayed numbers across all views.

## Not checked

- Huron and Polaris bindings on a live mixed catalog and a second organization.
- The complete controller, co-located arrays, competing models, Airflow and pages together.
- Multi-month growth on real data, partial-hour read costs and remote network latency.
- The scientific settings of the detectors, faulty pixels and satellite overlap policy.
- GitLab releases, registry, OpenShift, MarimoHub integration, phones and screen readers.

Earlier designs and measurements are under `.local/plan-prototypes/` on the development
machine. They are reference material only. No implementation or test may depend on that path.
