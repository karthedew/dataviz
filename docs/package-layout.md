# Package layout and implementation audit

The application is one distribution with a small notebook facade. Python modules
are grouped by responsibility; callers import their implementations from those
packages. The old flat import paths are removed. The public `ci.state()`, `ci.ui`,
`ci.app()`, `ci.places`, `ci.page()`, `ci.project()` and `ci.satellite()` calls remain.

The code is in two packages, and the data of a study is in neither:

| Where | What |
| --- | --- |
| `src/constellation_insights/` | The UI library and the web application. It never reads observations and never imports the other package. |
| `src/constellation_data/` | Optional tools: named locations, the collector, the lake and the weekly publication. |
| `notebooks/phenomenologies/<study>/data.py` | The only file of a study that reads data. `notebooks/soh/data.py` does the same for State of Health. |
| `storage.toml` | The S3 buckets and folders a `data.py` can open by name. |

[Bring data into a notebook](data.md) shows how they fit together.

In the next table, `storage`, `collection` and `publishing` belong to `constellation_data`.
The rest belong to `constellation_insights`. There is one web
application: `ci app` starts `server/application.py`, a Starlette application. It serves the
globe, the studies, State of Health and `notebooks/analysis.py`. The `constellation-insights`
command in `constellation_data/cli.py` collects, publishes and checks data.

| Package | Responsibility | Dependency rule |
| --- | --- | --- |
| `notebook_state` | State shared by cells, components and the page address: values, selections, UTC intervals and what the host tells a session | Reached through `ci.state()`, `ci.satellite()` and `ci.ui`. It is not called `state`, because importing such a package would replace the `ci.state()` function. |
| `config` | Application, constellation and product declarations, Studio views, validation | Configuration loading uses only the standard library. Array schemas are plain values; array validation belongs in storage. |
| `authoring` | Create, register and check notebooks; starter templates | Inspect and compile helper files without executing them. Run strict Marimo checks on entrypoints. |
| `cli` | Notebook commands and existing operational commands | Load operational/storage code only for commands that use it. |
| `server` | HTTP, cookies, notebook mounts, shell, Overview, tile routes | The host owns request transport. Reusable UI does not require a running host. |
| `ui` | Python layout, controls, linked outputs, study theme and existing figures | Accept supplied values. The study frame provides shared styling; outputs retain widget identity. |
| `ui/browser` | Selection state, mounting/disposal, catalogs, charts, bindings and solar rendering | One assembled runtime per context. DOM resources and interaction ownership are released on disconnection. See its [module guide](../src/constellation_insights/ui/browser/README.md). |
| `geography` | Place lookup, geographic outlines, MBTiles descriptions and reads | No HTTP dependency. `server.imagery` translates tile reads into responses. |
| `science` | Domain calculations, projections and optional declared pages | Pure calculations do not initialize the weekly catalog or open storage. Backend imports are local to operations that need them. |
| `storage` | Fixture decoding, query readers, snapshots, Icechunk/Polaris adapters | `storage.samples` is independently usable with numeric libraries alone. Importing it must not load a backend. |
| `collection` | Provider requests, isolated decoders, scheduling and ingestion | Report unavailable processing explicitly; do not claim derived products were updated when no engine ran. |
| `publishing` | Algorithm materialization, weekly batches and publication jobs | Keep publication behavior separate from notebook/UI imports. |
| `assets` | Existing map engines, scientific renderers, fonts, imagery and vendor files | Shared resources are bundled in the wheel; browser URLs remain stable. |

`_paths.py` owns installed-asset paths and project discovery. Project data is
resolved from an explicit configuration environment variable, a declaration in
the working directory or its parents, then the source checkout when available.
An installed wheel does not assume the project is next to `site-packages`.
The adapter subprocess remains self-contained because it runs in its own Python
environment.

## Audit scope

The audit compared the current working tree, including untracked implementations,
with commit `41b58c1` and the current-priority requirements in
[IMPLEMENTATION_PLAN.md](../IMPLEMENTATION_PLAN.md). Existing modules outside that
diff were included where new code depended on them. Future optional science
platform phases were assessed as incomplete capabilities, not treated as already
implemented features.

The plan previously described several flat package modules and explicitly omitted
collection and publishing. It therefore did not define a complete package
migration. Its package map now includes those responsibilities.

## Standards and design findings addressed

- Moved 49 root modules into responsibility-based packages and updated imports,
  entrypoints, templates, algorithm declarations, tests and documentation together.
- Split the large browser workspace implementation into modules with explicit
  ownership and a shared bundle manifest. Original tested renderers remain shared.
- Moved pure sample decoders out of the weekly storage implementation. Executing
  Lightning models, solar-wind aggregation and volcanology helpers no longer
  initializes Icechunk, Zarr or the checkout's weekly catalog.
- Separated MBTiles data access from Starlette route handling.
- Removed hard-coded module-depth assumptions from project and resource paths.
- Released disconnected chart cursors, obsolete Atlas ports and detached theme
  roots instead of retaining interaction state after a view disappears.
- Made `ci.ui.study(...)` provide the bundled galaxy background, typography,
  controls and panels automatically. `ci.ui.region(..., framed=False)` exposes
  unboxed composition without detecting specific component tags. Space Weather
  uses this to place its tall solar scene directly on the shared background.

## Specification findings addressed

- Extracted shared field/schema constants so validating configured constellations
  and geographic products works in a Python process without site packages.
- `ci check` now compiles nested Python helpers and checks their project-qualified
  imports. Syntax errors no longer disappear behind notebook discovery.
- The installed-wheel check executes the actual Lightning, Fire and Space Weather
  entrypoints, verifies their data and composition, and checks dependency isolation.
  It no longer compares the new Fire workspace to obsolete preview HTML.
- Unsupported legacy page rendering and automatic source-product derivation now
  produce actionable diagnostics. Successfully committed source measurements stay
  available even when a downstream engine is missing.
- Historical product catalogs continue to recognize the original serialized
  aggregation entrypoint after the Python module moves. Immutable releases do not
  need rewriting merely because implementation files moved.

## Remaining implementation gaps

The optional legacy `phenomena/*/phenomenon.toml` page engine and automatic
source-product derivation engine are absent. Their diagnostics identify the
missing capability rather than inventing results. These are distinct from the
working notebook UI and the existing weekly algorithm publication path.

Live Huron/Polaris deployment, the full proposed controller platform, remote
performance budgets and production migration remain outside this local audit.
The implementation plan retains their separate acceptance criteria.

## Verification

The completed migration and UI refinements passed 1,179 Python tests and 278 JavaScript tests, Ruff
lint/format checks, `ci check`, and configuration validation. A freshly built wheel
passed the outside-checkout smoke. Browser review confirmed the shared galaxy,
unframed Sun, linked flare details, and working solar replay at desktop
and narrow widths.
The final loading measurements and remaining integration limitations are recorded
in [Notebook loading measurements](performance.md).

Run the complete repository checks after changing these seams:

```sh
uv run pytest -q
node --test --test-isolation=none tests/*.test.cjs
uv run ruff check
uv run ruff format --check
uv run ci check
uv run constellation-insights validate
uv build --wheel
uv run python scripts/check_notebook_wheel.py dist/constellation_insights-0.1.0-py3-none-any.whl
```

The wheel smoke runs outside the checkout with an installed copy and explicit
project files. Fresh-process tests exercise configuration without site packages
and fixture/science helpers while rejecting imports of backend modules. Browser
checks complement these contracts for actual layout, solar animation and linked
selection behavior.
