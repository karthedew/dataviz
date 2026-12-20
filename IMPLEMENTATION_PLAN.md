# Constellation Insights implementation plan

Revised 2026-12-19 on `phenomenology-framework`. This is the target design. The running kind
lakehouse is our active development environment. Existing data for this application is disposable.
There is no data migration, compatibility period or requirement to reproduce old publications.
The switch and any deletion of old data are separate from creating the new bucket.

**Application name.** Constellation Insights is the application and the name of its first
Huron organization. The [distribution and CLI](pyproject.toml) use `constellation-insights`.
Python notebooks use `import constellation_insights as ci`. The examples below show the
planned workflow commands, notebook facade and `constellation-insights.toml` deployment file.
Application environment variables use the `CONSTELLATION_INSIGHTS_*` prefix.

## What we are building

1. **A scientific data store.** Browse Constellation Insights by provider and satellite. Read a single
   named array with its coordinates or open related arrays as a dataset.
2. **Reproducible studies.** Prepare observations once. Compare several algorithms on the
   same observations, keep their results separate and replay the events each one identifies.
3. **Composable notebooks.** A phenomenology folder holds the page, notebook, Studio views,
   datasets and event models. Adding one requires no change to the core.
4. **One loader and one workflow controller.** Declarations describe the data and its dependencies.
   Airflow starts the controller, which schedules independent work concurrently.
5. **Selective deployment.** Teams edit `constellation-insights.toml` in a checkout.
   Pull requests get checks and previews. One release image runs the site and the controller.
6. **Fast pages with defensible numbers.** Every reported result can be traced to the data,
   coverage and method behind it. See the [performance budgets](#budgets).

## Decisions taken

| Area | Decision |
| --- | --- |
| Development | Keep using the full stack. Start Constellation Insights from empty repositories, collect live data and re-fetch available history |
| Existing system | Retire all six DAGs, the weekly Atlas, its maintenance, old commands, old links and notebook API. No parallel polling, conversion, redirects or shims |
| History | Start a new collection history at reset. Keep source revisions from then on. Explicit development resets may discard an entire generation |
| Organization | One bucket per Huron organization → provider catalog → constellation namespace → satellite repository. Networks use the same pattern |
| Scientific data | ArrayFrames with named dimensions, coordinate references and scientific attributes. Preserve the provider's own product level |
| Processing | Keep single-platform work with the satellite. Give combined observations and independent models their own repositories by phenomenology |
| Lightning | Collect all 60 minutes from both GOES spacecraft from the first run. Expose gaps and overlaps |
| Pages | TOML manifests, a common renderer, editable notebooks locally or in MarimoHub, presentation and bulletin views in Studio |
| Exploration | Keep sharing and event replays. Remove Findings and story groups |
| Backup | Optional per deployment and off in development |

Start with the [interactive architecture guide](docs/architecture.html) or the
[nine editable UML diagrams](docs/architecture.puml). For implementation details see
the [author workflow](#author-workflow) and [notebook facade](#notebook-facade).
The [storage layout](#storage) proposes the exact slugs, the `phenomenologies` catalog for our own
results and the boundaries between repositories. [CONTEXT.md](CONTEXT.md) defines the vocabulary.

## Where this stands

**Development setup, 2026-12-19.** The RustFS bucket `constellation-insights` exists and
was verified empty. Huron's managed development config declares the organization at
authorization revision 2. Repeated in-memory startup verified the declaration. The local
Huron cluster had no API deployment, so live reconciliation, native bindings, catalog
provisioning and workflow cutover remain outstanding. No grants or data were moved.

The existing [Polaris client](src/constellation_insights/polaris.py) addresses one catalog and one namespace
and prefixes repository names. The [array contract](src/constellation_insights/contract.py) already describes
CF-1.11 fields. The [writer](src/constellation_insights/lake.py) assigns generic dimensions that the reader
later reconstructs. The website still reads a sampled weekly Atlas.

Scratch prototypes proved individual parts of the previous design. A local loader, writer,
controller and event prototype passed 770 Python and 134 Node tests. Fire and lightning pages,
Studio, deployments, previews and documentation were tried separately. Those results inform
this plan. They do not verify the new catalog layout, ArrayFrames, competing models or a full
deployment. See [what remains unverified](#not-checked).

## Target shape

### Package

Packages import only downwards. `tests/test_layers.py` enforces the table.

```text
src/constellation_insights/
  __init__.py   # page, follow, events, event, tag and ui, loaded on first use
  config.py     # constellation-insights.toml and CONSTELLATION_INSIGHTS_* (standard library)
  cli.py, new.py, preview.py     # commands may import everything
  declare/      # declarations (the one loader), frames, places, contract, instruments,
                #   platforms, missions, validate, tree
  storage/      # arrayframe, lake (the one writer), polaris, reads, identity
  derive/       # merge, hourly, strongest, classes, series, scores and late data
  detect/       # detectors, runs, tags, replay
  collect/      # fetch, adapter_host, pipeline
  control/      # controller
  ui/           # page, selection, components, explorer, view, studio, share
  server/       # routes, cache
  assets/{core,globe,charts,view,studio,vendor,textures}/
```

| Package | May import |
| --- | --- |
| `declare` | nothing above it |
| `storage` | `declare` |
| `derive`, `detect`, `collect` | `declare`, `storage` |
| `control` | `declare`, `storage`, `derive`, `detect`, `collect` |
| `ui` | `declare`, `storage`, `derive`, `detect` |
| `server` | `declare`, `storage`, `detect`, `ui` |

Every package may import `config.py`. The package is called `detect/`, because a package `events/`
would hide the function `ci.events`.

### Repository

```text
constellation-insights.toml
constellations/<id>/constellation.toml       # shared instruments and defaults
constellations/<id>/satellites/<slug>.toml  # one file per spacecraft
sources/<id>/source.toml, adapter.py
phenomenologies/fire/
  phenomenology.toml            # the page
  notebook.py                   # editable analysis using the page facade
  datasets/detections.toml      # derived datasets, with a .py beside "python" ones
  models/<id>.toml              # measurement transforms and event detectors
  events/<kind>.toml            # event schema, context and replay
  page.py                       # optional reusable component builder
  views/{observations,presentation,bulletin}/   # Studio
  notebooks/                    # studies contributed by scientists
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

## Author workflow

Design for four common changes. Each has one starting point.

| I want to… | Edit | The application supplies |
| --- | --- | --- |
| Enable a constellation or change a default | `constellation-insights.toml` | Selection, validation and an explanation of which tasks and pages change |
| Add a spacecraft to a known feed | One file under `constellations/<family>/satellites/` | Shared instruments, fetch expansion, repository address, navigation and dependent datasets |
| Study a measurement | A notebook using `ci.page` and `ci.ui` | Data access, time controls, sidebar, rendering, replay and sharing |
| Publish another filter or detector | A model declaration and optional implementation beside it | Input checks, scheduling, versioning, storage, sidebar discovery and comparison |

### A constellation can grow one file at a time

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

A new notebook starts with a page name. The manifest supplies the default reads, models,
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

### Shared geography

Geography belongs to the application shell. Every Earth map uses one place
index, search control, selected pin and label layout. The projection supplies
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

### Right sidebar and models

The explorer is composed from the page declaration. Hide sections the page does not declare.
Keep the selected period and map position while users switch sections.

| Section | Lightning example | Effect |
| --- | --- | --- |
| **Measurements** | Energy, quality, instrument, coverage, record list | Inspect or narrow the active measurements. Report selected and total counts |
| **Models** | Measurement model = all or quality screened. Event model = cells or density | Choose each independently, inspect version, parameters, input, coverage and readiness |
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
- **Execution** defaults to selecting materialized results. A notebook can try a new model
  locally on pinned arrays without writing to shared storage. A shared result requires a
  declared, versioned calculation and controller execution. Model selection in the site
  cannot launch arbitrary Python. A missing or empty result keeps the sidebar usable.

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
- **Scientific fields** follow the existing [CF-1.11 conventions](src/constellation_insights/contract.py)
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
`constellation-insights-phenomenologies`. Present **Models** as a grouping in the explorer.
Its entries point to sibling repositories such as `storm-cells` and `storm-density` inside
the `lightning` namespace.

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

`/p/fire/` is the operational page and runs without a kernel. Studio views sit beside it at
`/v/fire/presentation/` and `/v/fire/bulletin/`, with a kernel per reader.

A view holds only its own sections. Page, styles, slide keys and print rules live once, in
`assets/studio/<kind>.html`. It reads the notebook's `view`. Use stable component IDs, independent of display labels.

```html
<section>
  <h2>Radiative power</h2>
  <p>The strongest released <b mo-value="view.metrics.highest_power.text"></b> MW.</p>
  <marimo-output value="view.panels.power"></marimo-output>
</section>
```

- Text numbers come from the data, so a sentence cannot go out of date.
- A new kind of view is one more template.
- `marimo-studio` is experimental. Keep the exact version, and all use of it in `ui/studio.py`.

The prototype covered fire only. Check each new view against its operational page.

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
Later add `/notebooks/new?from=<path>` to MarimoHub. A study contributed by pull request is
served at `/n/<id>/` once merged.

## One deployment file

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
declarations. Use `constellation-insights run --follow` and `constellation-insights serve`
locally. Use the chart and single DAG on the active kind lakehouse. OpenShift uses another
set of values.

1. Run lint, Python, Node, declaration, page, documentation, chart and image checks without
   secrets in pull requests. Require a single `ready` result.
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
| Operate | Where and how to deploy, pull requests and previews, lakehouse and Airflow, backup and restore, troubleshooting |

- **The reference cannot drift.** It is printed from the tables the loader checks with. A key
  without a meaning or an example fails the build, and so does a file type without a page.
- **Examples run** in the tests, in a temporary copy with the bundled data.
- Document both the short examples and the complete expanded configuration. Include a guide
  from a blank notebook to a saved comparison of two storm models. Update those pages and
  examples in the same pull request as the code.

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

## Phases

The first deliverable is a scientist opening a lightning notebook from a clean deployment,
choosing a measurement model, comparing storm assignments and sharing a replay. Use the same
loader, writer and renderer that the rest of the system will use. The full-stack rehearsal
precedes the switch. Other phenomenologies follow the working example.

### Phase 0. Establish the development baseline

- Bring the useful prototype fixtures and regression tests into version control. Start CI,
  the documentation site and a clean-checkout test. Preserve scientific examples while
  removing Findings, story groups and tests for discontinued behavior.
- Keep existing maintenance paused. Inventory the old jobs and resources by owner for
  retirement. Do no maintenance work on their data and build no migration tool.
- Give the new application an empty-store mode and an explicit offline fixture mode.
  Retire the Atlas code, weekly publisher, bootstrap from samples, old URLs, commands and
  tests that require those paths as their entry points are replaced. Keep the running
  deployment separate from the new build until Phase 6.

**Exit.** CI runs without a live store or private prototype files. Starting the new site
on empty storage reports coverage pending. It writes no data.

### Phase 1. Declarations, packages and author tools

- Implement `constellation-insights.toml` selection and `CONSTELLATION_INSIGHTS_*` overrides.
  Test configuration precedence in the CLI and Python package.
- Establish the [package dependencies](#package) and enforce them with `tests/test_layers.py`.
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

Build the overview clock, navigation, products, Analysis, offline export, contributed
studies and MarimoHub runtime. Coordinate the one-click notebook route with MarimoHub.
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
node --test tests/*.test.cjs
uv run --locked ruff check
uv run --locked ruff format --check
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
- GitHub releases, registry, OpenShift, MarimoHub integration, phones and screen readers.

Earlier designs and measurements are under `.local/plan-prototypes/` on the development
machine. They are reference material only. No implementation or test may depend on that path.
