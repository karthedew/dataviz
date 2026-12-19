# Implementation plan: dataviz as a phenomenology framework

Written 2026-12-18 against the first commit on the branch `phenomenology-framework`. This is the
third version. It adds your answers on Studio views, history, events, storage tiers, the single
controller, documentation and pull request previews. All prototypes ran in scratch copies.
Only steps 1 and 2 of Phase 0 are done.

## What we are building

1. **Composable notebooks.** A phenomenology notebook is analysis plus a few component calls.
   One function plugs it into the site.
2. **One folder per phenomenology.** It holds the page, notebook, Studio views, derived
   datasets and event kinds. Adding one does not touch the core.
3. **Nothing collected is ever lost.** Every version of every row stays readable.
4. **One loader, one controller.** One module reads the declarations. One module decides what
   is due and runs independent work at the same time.
5. **Selective deployment.** `dataviz.toml` chooses what runs.
6. **Changes by pull request.** Each one is checked, can be opened as a running preview, and
   goes live as one image that can be rolled back.
7. **Fast pages.** The [budgets](#performance) are measured in Phases 7, 10, 11 and 12.

## Decisions taken

| Question | Decision |
| --- | --- |
| Pages | Declared in TOML and drawn by a new engine, one phenomenology at a time |
| Old notebook API | Clean break, no shims. Old pages stay until they are ported |
| Deployment model | Teams clone this repository and edit `dataviz.toml` |
| Studio | Presentation and bulletin views on top of the default operational page |
| History | Kept forever. No source has an age limit |
| Findings tab and story groups | Removed. Sharing stays |
| Going deeper | Any page or event opens as an editable notebook, in MarimoHub or locally |
| Replays | Play **events**: stored, tagged groups of rows with reproducible ids |
| Storage | Bronze by constellation, satellite and data group. Silver and gold above it. Polaris catalogs all of it |
| Work | One controller. Airflow only starts it |
| Lightning | Collect all 60 minutes of each hour, not 20 |
| Backup | Optional for each deployment, set in `dataviz.toml`. Off by default |

## Where this stands

| Part | State |
| --- | --- |
| Live cluster | `constellation_maintenance` is paused and all 17 `keep` limits are `"forever"`, since 2026-12-18 |
| This repository | The same limits are gone, with a test that keeps them out |
| Directory move | Scripted. Needs [two corrections](#phase-1-move). With them, all tests passed |
| Loader, storage, controller, events | Prototyped together. 770 Python and 134 node tests passed. Five rules still have [gaps](#rules-the-controller-must-follow) |
| Page engine, notebook API | Prototyped for fire and lightning. Not yet joined with the controller. 23 older tests fail on it, because the page format changed |
| Studio views | Prototyped for fire |
| Image, chart, checks, previews | Prototyped in Docker and a throwaway Kubernetes cluster |
| Documentation site | Prototyped: 32 pages, 12 of them generated from the code |
| Object storage, Polaris and Airflow with the new code | **Not run together.** [Details](#not-checked) |

## Today's code

- **Four modules read declarations:** `catalog.py`, `registry.py`, `declare.py` and
  `products.py`. Constellations and algorithms are loaded twice.
- **22 ways to start work:** 9 commands, 7 scripts and 6 DAGs.
- **Two stores.** Pages read the *Atlas*, a published week thinned to about 5,000 rows a page.
  The *lake* holds every collected row. The new pages read the lake.
- **An engine contract without an engine.** The tests pin signatures and a wire format for
  panels that do not exist, so `dataviz validate` crashes on the first valid page manifest.
- **Phenomenology logic in the core.** Page names are checked in 13 modules and in `app.js`.
- **A flat layout:** 40 Python files and 44 asset files in two folders.
- **Work in progress.** Phase 1 moves almost every file, so commit other work before it starts.

## Target shape

### Package

Packages import only downwards. `tests/test_layers.py` enforces the table.

```text
src/dataviz/
  __init__.py   # page, follow, events, event, tag and ui, loaded on first use
  config.py     # dataviz.toml and DATAVIZ_*; standard library only
  cli.py, new.py, preview.py     # commands; they may import everything
  declare/      # declarations (the one loader), frames, places, contract, instruments,
                #   platforms, missions, validate, tree
  storage/      # lake (the one writer), polaris, reads, identity (files against stores)
  atlas/        # today's published week. Deleted in Phase 15
  derive/       # kinds/: merge, hourly, strongest, classes, series, scores; days (what is late)
  detect/       # events: detectors, runs, tags, replay
  collect/      # fetch, adapter_host, pipeline
  control/      # controller
  publish/      # weekly publication for the old pages. Deleted in Phase 15
  ui/           # components, view, page, studio, share
  server/       # routes, cache
  assets/{core,globe,charts,legacy,view,studio,vendor,textures}/
```

| Package | May import |
| --- | --- |
| `declare` | nothing above it |
| `storage` | `declare` |
| `atlas`, `derive`, `detect`, `collect` | `declare`, `storage` |
| `publish` | `declare`, `storage`, `atlas`, `detect` |
| `control` | everything above except `ui` and `server` |
| `ui` | `declare`, `storage`, `atlas`, `derive`, `detect` |
| `server` | `declare`, `storage`, `atlas`, `detect`, `ui` |

Every package may import `config.py`. The package is called `detect/`, because a package `events/`
would hide the function `dv.events`. The table was compared with all imports of the prototypes.
Phases 1, 4 and 10 move what still breaks it.

### Repository

```text
dataviz.toml
constellations/<id>/constellation.toml
sources/<id>/source.toml, adapter.py
phenomenologies/fire/
  phenomenology.toml            # the page
  notebook.py                   # the operational page, editable; optional
  datasets/detections.toml      # silver and gold datasets, with a .py beside "python" ones
  events/fire.toml              # event kinds
  views/{observations,presentation,bulletin}/   # Studio
  notebooks/                    # studies contributed by scientists
  panels.py, assets/            # custom panels; optional
  tests/
events/tag.toml, tags/          # groups of rows tagged by hand, and their event kind
data/                           # bundled samples
website/                        # documentation, served at /docs/
deploy/                         # chart, kind settings, release script
```

`algorithms/`, `docs/`, `dags/`, `notebooks/studio/` and the folder READMEs go away as their
content moves. Today's `phenomenologies/fire.toml` stays beside the folder until Phase 15.

## Storage

### The tree

```text
<root>                            [storage].prefix, one Polaris namespace per deployment
  bronze/                         as observed, every version, never deleted
    goes_r/                       constellation: a namespace
      goes_19                     satellite: one Icechunk repository
        glm/flashes/2026-12-18      instrument / dataset / partition
        glm/flashes__history/2026-12
        exis/xrs  mag/magnetometer  elements  operator_status ...
      goes_18
    jpss/  eos/  gpm/  landsat/  sdo/  l1/
    ground/ airports  usgs_seismic  usgs_volcanoes  iu_seismographs  noaa_swpc
  silver/  fire  lightning  earthquake  space_weather  volcanology  weather  orbits  imports
  gold/    fire  lightning  earthquake  space_weather  volcanology  weather
  events/  storm  fire  flare  earthquake  volcano_alert  xray_anomaly  tag
  ops/     runs  state  quarantine  raw
```

| Tier | Holds | Can be rebuilt |
| --- | --- | --- |
| **Bronze** | What each satellite or network reported | No |
| **Silver** | One cleaned dataset per subject: merged satellites, faulty pixels marked, newest revision | Yes, except `imports` (the bundled samples) |
| **Gold** | Small summaries and scores that pages read | Yes |
| **Events** | Storms, fires, flares, alerts, anomalies, tags | Yes, except replaced ids, so it is never emptied |
| **Ops** | Run log, state, rows that failed a check, raw responses | No. Nothing is deleted by age. Guards 2 and 3 also cover the last two |

- **A dataset id is its path:** `bronze/goes_r/goes_19/glm/flashes`. The 35 datasets of today
  give 125 paths in 23 repositories, without a clash.
- **A source never spells a path.** Its rows name a satellite and an instrument, and the
  constellation files say where those belong. A satellite has a `slug`, so a new display name
  moves no data.
- **Twelve short names change,** because the source leaves the path and two pairs would clash.
- **One repository per satellite** is the layout you asked for, and it costs little: stored
  size differs by 4% between the four layouts tested. Reading three satellites from bronze took
  45% longer, but pages read silver and gold.
- **Daily partitions only above 20,000 rows a day:** flashes and fires in bronze (per satellite)
  and silver, and the members of their events. Everything else is monthly, and so is all of gold.
  With daily partitions everywhere, a commit takes twice as long after a year.

**Size:** bronze grows by about 5 GB a year, silver by 4 GB. This is projected from two days.
Collecting every minute of lightning adds about 6 GB a year.

**Iceberg: not now.** It would add a second reader and writer. If people want SQL, gold and
events can be exported to it.

### Keeping every version

- Each row has `_seen`, the moment we stored it. A row that is revised, moved or withdrawn goes
  to `<dataset>__history` in the same commit, with the time and the reason.
- A version that arrives late, or twice in one download, goes to the history as well.
- `as_of=<time>` shows what bronze held at that time, also after old snapshots are gone.
- Rows a source filters out today, such as low-confidence fires, are stored. Silver filters.
- Columns a source discards today, such as the second X-ray band, are stored where the feed has
  them. What is still left out stays listed under `discards`, and you confirm that list once.
- Rows that fail a check go to `ops/quarantine` as text. Small feeds that cannot be asked for
  past days also keep their raw responses in `ops/raw`.
- Satellite positions are calculated, so they move to `silver/orbits`. The orbital elements
  must first keep the five columns they discard today.

**Tested:** 720 random histories agreed with a simple model that keeps everything. An
independent attempt of 160 more, with clocks jumping back, also lost nothing. One small hole is
known: a value overwritten in place, next to an added row, gets past guard 2.

**Guards against deletion,** from cheapest to last resort:

1. `keep` is an error in a source file.
2. A bronze commit whose arrays shrink is refused.
3. Icechunk's own switches forbid deleting groups, branches and tags in bronze.
4. Bucket versioning keeps deleted objects for 30 days.
5. [**A daily backup**](#backup), if the deployment switches it on.

Guards 1 to 3 stop accidents. Someone with the write key can still get around them.

### Backup

A deployment switches it on with `[backup]` in [`dataviz.toml`](#one-deployment-file). Without that
section nothing is backed up, and `dataviz status` says so without failing.

- **Daily.** The controller copies only what is new since the last backup.
- **Older states stay:** the last 30 days and one state a month. A mistake in the store then does
  not overwrite the last good copy.
- **It holds** the whole store and a list of what Polaris catalogs. Accounts and rights are not in
  it, because the deployment creates those.
- **`dataviz restore <date> --to <place>`** rebuilds a store in a new place and never overwrites one.
- **A failed backup** makes `dataviz status` fail, and so does a target on the disk that holds the
  store, where that can be seen.

The kind lakehouse is a test environment and runs without a backup. If one is ever wanted there,
it needs a disk other than `/data1` and a timer on the machine itself that runs `dataviz run
backup`, because a folder cannot be added to a running kind cluster.

This section is new and has not been prototyped.

### Who may do what in Polaris

| Account | Data tiers | `ops` |
| --- | --- | --- |
| Writer, used by the controller | write | write |
| Reader, used by the site, scientists and Analysis | read | read |
| Preview | read | read |

Finer accounts per tier work in Polaris and were tested. They are left out because one
controller runs every kind of task. A scientist's results enter the lake by becoming a declared
dataset in a pull request, so no account needs to write studies.

### Migration

1. Copy each repository into the new paths, oldest snapshot first, so revised values become
   history rows. Copy the run history and collection state too.
2. Compare row counts and hashes for every dataset. A trial on 828,578 rows was identical.
3. Run the old and the new pipeline side by side for a week, each with its own layout, and compare
   daily. Providers are asked twice in that week.
4. Switch readers with one setting. Setting it back undoes the switch.
5. Copy the Atlas, its tags and its twelve week branches to `legacy/atlas`. Saved links keep
   working.
6. Keep the originals until you say otherwise. **No clean-up may run on them,** also not the new
   `maintain`: only their old snapshots hold the earlier values of revised rows.

## One loader, one controller

`declarations.py` reads every TOML file into one checked object, with the standard library only.
It replaces `catalog.py`, `registry.py`, `declare.py` and the loading half of `products.py`.
Each key is described once, in a table that both validates files and produces the documentation.

`controller.py` has four functions: `graph`, `plan`, `execute` and `run`.

| Kind of task | One for each | Due when |
| --- | --- | --- |
| `collect` | Source | Its time has come, or its last run was cut off |
| `repair` | Source that can be asked for past hours | Every six hours, and once more after a week |
| `derive` | Silver or gold dataset | An input partition, its code or its declaration changed |
| `events` | Event kind | Its dataset or its rule changed |
| `maintain` | Repository | Daily. Old snapshots only, never rows or a snapshot that pages still use |
| `publish` | The old pages' week | Hourly, until Phase 15 |
| `backup` | Deployment | Daily, only if `[backup]` is set |

```sh
dataviz plan                  # what is due, and why
dataviz run                   # all of it, four tasks at a time
dataviz run --follow          # keep going as a service
dataviz run derive:gold/fire/hourly
dataviz run collect:noaa_glm --from 2026-12-01 --to 2026-12-08    # fetch a past period
dataviz status                # fails when a feed is close to losing data
```

**One DAG replaces six.** Every five minutes Airflow starts one pod that runs `dataviz run
--jobs 4`, then `dataviz status`. The same command works on a laptop. The price is that Airflow
shows one task, not one per source. `dataviz status` and `ops/runs` show the rest.

### Rules the controller must follow

Each rule answers a failure seen in a prototype. All are built. The last column says whether the
rule held up against the attacks of a second agent.

| Rule | Why | State |
| --- | --- | --- |
| 1. **Keep no list of finished work.** Computed data carries a note of the inputs and code it was made from, in the same commit as its rows | A crash, a late file and a new version become one case: plan again | Held |
| 2. **Let Icechunk combine commits.** If it refuses, redo the merge on the new data. Local folders also need a file lock | Without the lock, 6 of 240 confirmed writes were lost | Held |
| 3. **Spawn processes, never fork** | Icechunk hangs in a forked process | Held |
| 4. **Store rows first, then the list of files read** | A crash may read a file twice, never skip it | Held |
| 5. **Charge a killed run for what it downloaded,** and try again at the next tick. After three kills in a row, wait the normal interval | One trial lost 69,000 flashes, because the retry came after the feed had dropped them | Held locally. On object storage a lost pod still blocks its source for up to an hour |
| 6. **A task that comes up again with unchanged inputs is an error** | A missing day made `run` go on forever | Held |
| 7. **A rebuild with new columns is one commit.** Until it lands, the old dataset stays and what depends on it waits | Half-built input emptied what was made from it | Held on small datasets |
| 8. **Stored names are permanent.** Before each release and each run, compare declarations with the stores. While stored rows have no name, compute nothing from them | Renaming a satellite emptied silver and gold | One gap: a source and its silver renamed together |
| 9. **Switched off means not collected.** `enabled = false` keeps the stored rows readable, and is also how a source is retired | Switching off a satellite removed it from silver | Held |
| 10. **Large withdrawals need proof.** If a list lacks more than 10 rows and a fifth of its period, withdraw them only when the next list lacks them too | Half an answer withdrew half the rows | Gap for lists that move on. A fix was tried and worked |
| 11. **Do not trust the clock.** Ignore a next run further ahead than possible, and report stamps from the future | A clock that was ahead stopped a source | Held. `as_of` stays wrong for rows stored with a wrong clock |
| 12. **A damaged state file stops only its own task,** also when it is valid JSON with a senseless value | One bad file stopped all planning | Gap for senseless values |
| 13. **A key without a time belongs to the latest day that has it** | One earthquake was stored on two days | Wrong in 2 of 12 random orders. A fix was tried and worked |
| 14. **Check dated sources again** after one day and after seven | Files are sometimes published days late | Held in our own tests. Not attacked |
| 15. **Feeds that forget declare `reach`,** such as `"24h"`. `status` fails once half of it has passed without a collection | Otherwise the loss goes unnoticed | Held in our own tests. Not attacked |
| 16. **`run` ignores only network errors and refusals by a provider.** A fault in our own adapter fails at once | Our own bug looked like a provider's problem for a day | Gap |

Phases 5 and 7 close the five gaps and start from the tests that found them. `status` must also run
outside Airflow, or nobody is told when Airflow itself is down.

**Tested together:** kill tests at random moments, 41 in five runs and then 263 more with the
rules above, ended with the rows of an undisturbed run, as long as the interrupted feed still held
them. The joined prototype passes 770 Python and 134 node tests. All of this ran on local folders.

## Derived datasets

One file each, in the folder of the phenomenology. The kinds are `merge`, `hourly`, `strongest`,
`classes`, `series` and `scores`. `python` runs the script beside the file.

```toml
# phenomenologies/fire/datasets/hourly.toml
output = "gold/fire/hourly"
title = "Fire detections per hour, satellite and degree"
version = "1.0.0"
description = "Count, total, lowest and highest power in each cell of one degree."
kind = "hourly"
frame = "earth"
key = ["platform", "time", "lat", "lon", "band"]
primary = "total"
sampling = { design = "complete" }

[inputs]
rows = "silver/fire/detections"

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

- **Inputs may be patterns.** `bronze/*/*/*/detections` finds a new fire satellite by itself.
- **Every calculated column declares its type.** Rows reach the code sorted by time and key, so
  the order of arrival cannot change a result.
- **Scripts get data only through `inputs`.** They may import installed libraries, but not read a
  file, because the controller would not notice when it changes. The prototype does not refuse
  this yet.
- **The 14 algorithms** become such files. Six are converted with equal results. Seven need a
  decision about thinned samples or filled gaps, and each moves with its page. The last,
  `storm_detection`, becomes an event kind.
- **Anomalies** are a `scores` dataset in gold, without a threshold, plus an event kind that
  holds the threshold. It can then be questioned without computing the scores again.

## Events and replays

An **event** is a named group of rows: a storm, a flare, an unusual reading, or rows a scientist
picked. A **replay** plays one event on a clock, with whatever else was measured nearby.

```toml
# phenomenologies/lightning/events/storm.toml
title = "Lightning storm"
from = "silver/lightning/flashes"
where = [["counted", "==", true]]   # good flashes, once each, without faulty pixels
score = { stat = "count", name = "Flashes", unit = "1" }
partition = "day"

[detector]
kind = "cells"
cell = 0.1        # degrees
step = "20m"
core = 10         # flashes that make one cell and step count
gap = "1h"
min_rows = 100

[[context]]       # what else to play
dataset = "silver/weather/reports"
title = "Nearby stations"
margin = 1.0      # degrees around the event
value = "temperature"

[replay]
tail = "15m"
value = "energy"
```

| Detector | Groups rows by | Used for |
| --- | --- | --- |
| `each` | One event per row | Earthquakes |
| `runs` | Following a group until it pauses | Flares, volcano alerts, anomalies |
| `cells` | Busy cells that touch in space and time | Storms, fires |
| `files` | One file per event | Tags by hand |

- **Deterministic.** The same rows and rule give the same events and ids, whatever the order of
  arrival. Two days of real flashes gave the same 537 storms as one batch, hour by hour and in
  random order.
- **Ids carry kind and start:** `storm-20261217T1745-273ee8e837`. Finding one opens one partition.
- **Members are stored keys,** not a box and a time range. A box around the largest storm
  picked 8,126 flashes that are not part of it.
- **Members are never deleted.** An event that changed leads to its successor. A withdrawn one
  still shows its rows, with a notice. The reader is told which rows were revised since.
- **A new event's id can still change** while late data arrives. With 10% late rows, 18% of ids
  were replaced. Links follow the successor.
- **Tags** are files in `events/tags/`, merged by pull request. Each holds the expected row
  count and a hash, so it cannot quietly select other rows.
- **One player for every kind,** with clock, strips, map and time controls. A phenomenology may
  replace only the drawing, as the solar disk does in 30 lines.

```python
import dataviz as dv

storms = dv.events("lightning", start="2026-12-17", least=1000)
event = dv.event(storms.id[0])
flashes = event.rows()  # exactly the members
```

Addresses: `/e/<id>/`, `/api/event/<id>` and `/api/events/<kind>`.

**Lost unless you ask for them:** playing a whole week of flares in one go, replaying a volcano
without an alert, choosing the radius around a volcano, and the storm page's list of latest
flashes.

## Pages and notebooks

### The manifest

`phenomenology.toml` describes the default page. A short one, complete and valid:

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
rows = "silver/fire/detections"
rows_up_to = "24h"               # longer windows are answered from the summaries
summaries = ["gold/fire/classes", "gold/fire/hourly", "gold/fire/strongest"]

[[metric]]
label = "Detections"
stat = "count"

[[metric]]
label = "Highest power"
stat = "max"
field = "frp"
unit = "MW"

[[metric]]
label = "Median power"
stat = "median"
field = "frp"
unit = "MW"

[[metric]]                       # always four
label = "Newest"
stat = "age"
unit = "h"

[[filter]]
id = "power"
label = "Minimum power"
field = "frp"
op = ">="
options = [0, 10, 100]           # each must be an edge of the summaries
default = 0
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
keys, columns and units are reported before anything is drawn. A small dataset needs one line:
`scenes = "silver/fire/scenes"`.

### Rows and summaries

Thirty days of lightning are about 8 million flashes. Reading them takes 6 seconds and 1.7 GB,
so long windows are answered from gold.

1. **The window decides.** Up to `rows_up_to`, every answer comes from the rows. Above it, every
   answer comes from the summaries. The page says which. Fire and
   lightning both change over after 24 hours.
2. **Right, a range, or refused.** Counts, highest values and bars are exact. A median over
   more than a day is a range, such as 5.01 to 5.62 MW. Anything gold cannot answer is refused,
   with a sentence that names the window to choose.
3. **Three summaries,** each per hour and satellite: `classes` (a histogram), `hourly` (cells of
   one degree) and `strongest` (the 100 highest rows).
4. **Limits are declared.** `classes` is always exact at 1, 10 and 100, `hourly` only at its
   `limits`. For 12 MW, add it to `edges` in `classes` and to `limits` in `hourly`. A filter on
   day or night needs that column as a label in all three.
5. **`page.read` returns a table,** and components ask it questions. They do not know where an
   answer comes from, so one notebook serves every window. For your own calculations,
   `rows.frame()` gives a DataFrame of the rows, for windows that read rows. `rows.hourly()`
   works in every window.
6. **Every filter applies to every panel,** including a default one, or the panel says why not.
   The prototype dropped a filter silently in three cases. `validate` has to test this by
   building each page on made-up rows, for every window and filter choice.
7. **Gold must match silver.** The page works out up to two late days itself. With more it says
   that summaries are being made.

**Tested:** one unchanged fire notebook was right for 24 hours, 7 days and 30 days, and also worked
in a live marimo kernel. About 3.9
million numbers on the fire and lightning pages were compared with a plain count of all rows, and
none was wrong. Made-up rows did find errors at the poles, with missing values or places, and
with cells of 0.1 degree. A filter with a list of values failed on rows. Phase 10 fixes those.

### The notebook

A notebook is optional. It shows the same page with your own analysis in it:

```python
import dataviz as dv

current, live = dv.follow("fire")  # the page, and "check for new data"
live
```

```python
strong = dv.ui.keep("strong", "10 MW and above", ["frp", ">=", 10])
strong
```

```python
page = current()
rows = page.read("detections")
```

```python
view = page.show(
    dv.ui.map(strong.apply(rows), color="frp"),
    dv.ui.hist(
        strong.apply(rows),
        x="frp",
        bin=0.25,
        xscale="log",
        id="power",
        title="Radiative power",
    ),
    dv.ui.series(
        rows, y="frp", reduce="max", every="6h", id="peaks", title="Strongest detection"
    ),
    controls=[strong],
)
view
```

`page.show` is the one function that plugs a notebook into the site. Header, periods, filters,
list, map, details, sharing and replay come from the manifest. `dv.ui.custom` draws the marks
that your own function returns. An Altair or Matplotlib chart goes in a cell of its own and needs
that package installed. The open notebook shows it, `/p/fire/` does not.

### Studio views

`/p/fire/` is the operational page and runs without a kernel. Studio views sit beside it at
`/v/fire/presentation/` and `/v/fire/bulletin/`, with a kernel per reader.

A view holds only its own sections. Page, styles, slide keys and print rules live once, in
`assets/studio/<kind>.html`. It uses the names of the notebook's last cell. A metric is named
after its label:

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

Proven for fire only. The other phenomenologies get theirs with their port.

### Adding something

| Command | Creates |
| --- | --- |
| `dataviz new phenomenology quakes --reads silver/earthquake/events` | Page, notebook, default view |
| `dataviz new view quakes bulletin` | A Studio view with one section per panel |
| `dataviz new constellation terra --norad 25994 …` | A constellation with one satellite |
| `dataviz new source tide_gauges <url> …` | A source with one request |
| `dataviz new notebook hot_spots fire_study.py` | A contributed study |

Each command checks the whole tree and removes its files again if something is wrong. A
satellite is written once: sources say `"satellites"` instead of repeating its number.

### Sharing and editable notebooks

**Share** copies an address with the period, filters, selected row and data version. The same
query works on the page, its Studio views and the notebook.

- For about two days it shows the exact version. Later it shows the rows stored now for the same
  period, and says so.
- The names are `pin.gold.fire=<snapshot>` on every address, and `as_of=<time>` for events.
- Pages open a recorded set of snapshots, so silver and gold always belong together.

**Open in an editable notebook** downloads a `.py` file with the same page, period, filters and
rows. Run it with `uv run marimo edit`, or upload it to MarimoHub.

MarimoHub needs two additions: a runtime image with Python 3.14, marimo 0.25.2 and dataviz (it
has 3.12 and 0.23.10), and later `/notebooks/new?from=<path>` for one click instead of an upload.

**The way back** is `dataviz new notebook`, then a pull request. After the merge the study is
served at `/n/<id>/`.

## One deployment file

```toml
# dataviz.toml
[deploy]
phenomenologies = ["fire", "lightning"]   # omit to enable every folder
constellations = ["jpss", "goes-r"]       # omit to keep each file's own `enabled`
health = true                             # sources behind state of health and calibration

[storage]
# backend = "local"                       # omit to detect Polaris, as today
atlas = ".local/atlas"
lake = ".local/lake"
prefix = "constellation"
layout = "sources"                        # what pages read. "tiers" after the migration
read_workers = 4

[backup]                                  # optional. Without it nothing is backed up
to = "/mnt/backup/dataviz"                # a folder on another disk, or "s3://bucket/path"
keep_days = 30                            # and one state a month
```

- **Sources follow** from what the enabled pages, datasets and event kinds read, plus orbits and
  stations. A page that reads gold pulls in its silver, its bronze and their sources.
- **Precedence** is environment, then file, then default. Passwords and keys, such as those for an
  S3 backup, come only from the environment.
- **Found at** `DATAVIZ_CONFIG`, else the nearest `dataviz.toml` above the working directory, else
  the checkout's own file. The one in use is logged.
- **Shared stores.** Publishing a narrower set over a wider one is refused unless the prefix
  differs or `--replace` is given.

## Deployment, checks and previews

**One commit becomes one image.** The pages and the Airflow job run from it, so they always have
the same code and declarations. Today `install_dags.py` copies the working tree, including
unfinished files.

| Where | How | Use it for |
| --- | --- | --- |
| One machine | `dataviz run --follow` and `dataviz serve` | Development, a demo |
| **The kind lakehouse** | Helm chart, Airflow | **Start here.** Store and Airflow are there |
| OpenShift or another cluster | Same chart, other values | When others need to reach it |

### A pull request

1. **Checks** run on GitHub without secrets: lint, Python, node, declarations, pages, chart,
   image and documentation. One check, `ready`, is required.
2. **A comment** names the pages to look at, the platforms added and what needs a careful look,
   such as a new host to contact.
3. **A preview** runs the pull request's image beside production. It reads the shared store with
   a read-only account. Everything it writes goes to a private folder that disappears with it. A
   new source is collected there once.
4. **Merge, then approve the release.** The new version starts, draws its pages and only then
   takes over. In a test, 7,958 requests during releases, a broken version and a rollback were
   all answered.
5. **Rollback** points back to the earlier image. It does not undo data: an old version cannot
   write after a new one added a column. So add a column in one release and use it in the next.

- **Changing only a TOML file is a release too.** It adds about 0.1 MB to the image. Two halves
  of the system otherwise disagree about what is declared.
- **Previews are started by a script first.** Argo CD can do it automatically later, once a
  second person reviews. The kind cluster only answers on your own machine.
- **Pull requests from forks** get checks but no preview.
- "MR" is read as a GitHub pull request, because the remote is on GitHub. The steps are in
  scripts, so GitLab needs only another wrapper.

## Documentation

One Astro Starlight site in `website/`, served by the application at `/docs/`. Its version is
therefore the version that is running, also in a preview.

| Section | Pages |
| --- | --- |
| Start | Introduction, quick start, using the application |
| In a notebook | Plots and components, replays and events, analysis, sharing, MarimoHub |
| Add | Phenomenology, notebook, Studio view, constellation, source, dataset, event kind, tag |
| Declaration files | One generated page for **each** file type: source, constellation, phenomenology, dataset, event kind, tag, Studio view, `dataviz.toml`, notebook header |
| Look up | Components, commands, environment variables, sources, constellations, pages |
| How it works | Architecture, storage tiers, controller, events |
| Operate | Where and how to deploy, pull requests and previews, lakehouse and Airflow, backup and restore, troubleshooting |

- **The reference cannot drift.** It is printed from the tables the loader checks with. A key
  without a meaning or an example fails the build, and so does a file type without a page.
- **Examples run** in the tests, in a temporary copy with the bundled data.
- **Not in the prototype yet:** the pages on adding a notebook, dataset or tag, replays, sharing,
  MarimoHub, the controller, and backup and restore. The generated pages for datasets, event
  kinds, tags and Studio views are missing too.
- **Every page says** whether it describes today, the plan, or both.
- **Each phase updates the pages it makes untrue,** in the same pull request.

## Performance

Measured on one desktop with 32 cores, over 30 days: 2.8 million fires and 7.9 million flashes,
made by repeating real days. Times are the first build of a page in a new process, in
milliseconds, as the median of five. The store was RustFS with its data in memory. A small proxy
added the delay of another machine, each way: 2 ms away adds at least 4 ms to a request.

| Page | Requests | Same machine | 2 ms away | 10 ms away |
| --- | --- | --- | --- | --- |
| Lightning, 24 hours, from rows | 220 | 295 | 462 | 950 |
| Fire, 7 days, from rows | 333 | 690 | 869 | 1,388 |
| Fire, 30 days, gold in daily partitions | 1,417 | 1,050 | 2,823 | 8,971 |
| Lightning, 30 days, gold in daily partitions | 1,450 | 953 | 2,772 | 9,099 |
| **Fire, 7 days, gold in monthly partitions** | 84 | 168 | 223 | 415 |
| **Fire, 30 days, gold in monthly partitions** | 127 | 345 | 390 | 584 |
| **Lightning, 30 days, gold in monthly partitions** | 123 | 263 | 310 | 508 |

The last three rows also read many columns at once: 64 on the same machine and for 7 days, else
16. Far away, 16 was as fast as 64 for 30 days. **The plan uses that layout, with 16.**

| Also measured, on local storage | Result |
| --- | --- |
| Page data sent | At most 0.70 MB, or 0.23 MB compressed. The first design sent 39.7 MB for fire, 109.5 MB for lightning |
| 30 days from rows instead of gold | Fire 2.7 s, lightning 6.0 s and 1.7 GB of memory |
| `dataviz run` with nothing due | 1.0 s |
| `dataviz run` with one hour of new rows | 14 s with four jobs. One job took 1.8 times as long in an earlier test |
| Finding an event by its id | 44 ms |
| Comparing declarations with the stores | 0.09 s for 98 datasets |

**The price of monthly gold:** rewriting one subject's gold each hour takes 0.9 s instead of 0.5 to
0.6, or 6 s instead of 4.4 with the store 10 ms away. It adds about 4 MB each time, which makes
about 190 MB per subject (calculated) until old snapshots expire after two days.

**Lightning was measured with 20 minutes an hour.** Full hours bring three times the rows. By
estimate, the 24-hour page then needs about 0.7 s, and a filter change about 0.3 s, which is over
its limit of 0.2 s. Phase 10 measures it. If that holds, rows serve a new 6-hour window, and 24
hours come from the summaries.

**Not measured:** the time Polaris adds, a store on a real network and disk, several readers at
once, and the rewrite at the end of a long month. The monthly layout was tried on its own, not yet
in the joined prototype, and the test suite was not run on it.

### Design rules

1. **Cap the rows sent, not the rows counted.** Numbers use every row. The list, map and scatter
   marks get 5,000.
2. **Cache built views** by page, data version, window and filters. One request builds a missing
   view while the others wait.
3. **Cache decoded rows.** Filters a reader can change are applied after this cache.
4. **One server process,** so the caches are shared.
5. **Build default views ahead,** before readers are switched to new data.
6. **Monthly partitions in gold,** with a note for each day, so that only changed days are computed
   again. In silver and gold a column is one chunk, exactly as long as its partition. A longer
   chunk was slower and doubled the memory. Bronze uses chunks of 16,384 rows instead of 4,096.
7. **Read all columns of all partitions at once,** with 16 requests in parallel. Read only named
   columns, send each one once, and keep repositories open between requests.
8. **Work out partition names from the window.** Listing them takes 537 ms after ten years.
9. **Count only changed partitions.** Counting all of them doubles the commit time in a year.
10. **Ask which partitions changed** before reading any: compare stamps.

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

Pytest checks what does not depend on the machine. Timings are run by hand at the end of Phases
7, 10, 11 and 12, with nothing else running, on RustFS and Polaris.

## Phases

Sizes are relative. Each phase ends with [Verification](#verification) passing and the site
serving every enabled page.

| Phase | Work | Size | Needs |
| --- | --- | --- | --- |
| 0 | Protect the data, set the baseline | M | |
| 1 | Move into packages | M | 0 |
| 2 | One loader, one project file | L | 1 |
| 3 | Image, checks, releases | M | 2 |
| 4 | Storage writer and places | L | 2 |
| 5 | Controller | L | 3, 4 |
| 6 | Migrate and switch | L | 3, 5 |
| 7 | Silver, gold and events | L | 5 |
| 8 | Previews | M | 3, 7 |
| 9 | Page manifests | M | 2, 7 |
| 10 | Engine in Python | L | 7, 9 |
| 11 | Engine in browser and server, replay player | L | 10 |
| 12 | Notebook API, sharing, Studio, first pages | L | 11 |
| 13 | Space weather and volcanology | L | 12 |
| 14 | Overview, navigation, Analysis, MarimoHub | L | 12 |
| 15 | Remove the old path | M | 6, 13, 14 |

Steps 1 and 3 of Phase 9 can run beside 4 to 6. Phase 7 can be built on local data during the
week in which the old and the new pipeline run side by side. Phases 13 and 14 can run side by side.

### Phase 0. Protect the data, set the baseline

1. ~~Stop deletions on the live cluster.~~ Done on 2026-12-18.
2. ~~Commit the work in progress, including the retention change, on a new branch.~~ Done on
   2026-12-18, on `phenomenology-framework`.
3. Count a killed run's download against its budget. This is a bug today.
4. Remove the 90-day clean-up of daily Atlas tags in `jobs.py`. Then install 3 and 4, and the run
   log without its 90-day limit, on the live cluster, because it runs a copy of its own. **Needs
   your approval.**
5. Remove Findings and the story groups with the script. On a copy this was 26 files and about
   1,400 lines less, with both suites passing.
6. Add the checks to GitHub, without the image. Ignore ruff's PLR1711 for notebooks, because
   marimo writes such lines. From Phase 12, ignore it and B018 in the folder notebooks too.
7. Start `website/` with the pages that describe today, and serve `/docs/`. Its check must load the
   bundled samples first, or it fails on a clean checkout.

**Exit:** no job on the live cluster deletes anything by age. The checks are green on GitHub.

### Phase 1. Move

1. Run the move script: one commit, no change in behaviour. If it conflicts, run it again
   instead of merging by hand. Correct it first: take `story.css` and `story.js` off its asset
   lists, because Phase 0 deletes them, and let it also rewrite `notebooks/soh/*.py`.
2. Add `tests/test_layers.py`. Two small changes make it pass: `overview_layers` moves to
   `ui/overview.py`, and `validate.run` receives the component module.
3. Fix three references that fail silently: the code `archive.code()` generates, the logger name
   `dataviz.fetch`, and the file patterns in `validate._outside`.
4. Keep the text `"dataviz.aggregations:compute"`. It is stored in published snapshots, and
   renaming it changed results without an error.
5. Keep every `__init__.py` empty except the top one, which loads on first use. From Phase 10
   `ui/__init__.py` holds the components, so that `dv.ui.hist` works.

**Exit:** all tests pass. `dataviz export` gives the same page data, compared as parsed JSON.

### Phase 2. One loader, one project file

1. `declarations.py` replaces the four loaders, with the key tables and the generated reference.
   Old and new objects must compare equal.
2. `config.py` with a frozen `Project`. Use it in the four places that work out the root folder,
   and for all `DATAVIZ_*` settings.
3. Filter by `[deploy]`. Keep a *declared* list for checks and an *enabled* list for use. Until
   Phase 9, a table in `declare/` says what each old page reads, made from `weekly.FEEDS` and
   `archive.BEHIND`.
4. Tolerate a disabled page everywhere one is assumed: 12 functions and 4 places in notebooks
   and JavaScript. The list is in `findings/` of the prototypes.
5. A page whose data is missing shows "not yet published". Today it stops the whole site.
6. Read `"satellites"` in sources, and add `slug`, `rename` and `reach`.

**Exit:** `catalog.py`, `registry.py` and `declare.py` are gone. Each phenomenology works alone.
The committed `dataviz.toml` enables everything and changes nothing.

### Phase 3. Image, checks, releases

1. `Containerfile` built from a commit, never from the working tree. Adapter packages are
   installed during the build.
2. `dataviz serve --host`, `/healthz` and `/readyz`.
3. The Helm chart and `release.sh`. The existing DAGs run as pods from the image.
4. Delete `install_dags.py`. **Needs your approval:** it changes the lakehouse's Airflow values.

**Exit:** a poll and a publication succeed from the image. Pages and Airflow report the same commit.

### Phase 4. Storage writer and places

1. `lake.write` with history, `_seen`, `as_of`, stamps, retry and the bronze guard. It is the only
   way to change bronze.
2. `places.py`, with a file of all expected paths that a test compares. Changing it means moving
   data.
3. Nested namespaces in `polaris.py`. Creating a repository twice opens it.
4. Give the three ledgers (lists of files already read) `time` in their key. For the seven
   datasets whose key has no time, keep an index from key to partition.
5. `ops/quarantine`, and `ops/raw` for feeds that cannot be asked again. Remove the filters from the
   sources and add the discarded columns. The old pages keep the old filters when they read. The
   run log has no age limit.
6. Compare declarations with the stores, as `dataviz validate --stores`. The code goes into
   `storage/identity.py`. Register stores that already exist on object storage once, because it
   lists only those it created.

**Exit:** 300 random histories equal the model, locally and on RustFS. Today's clean-up cannot
delete from bronze.

### Phase 5. Controller

1. State and leases per task, in `ops/state`.
2. `graph`, `plan`, `execute`, `run`, with `collect`, `repair`, `maintain` and `publish`, following
   the [rules](#rules-the-controller-must-follow).
3. Close the gaps in rules 10, 12 and 16. Shorten the hour for which a lost pod blocks its source.
4. Keep one of the four places free for collections, and share the days of a long rebuild between
   the others. Today's prototype computes them one after another.
5. `plan`, `run`, `run --follow` and `status` replace `pipeline run`, `repair`, `gc` and
   `backfill`. `run collect:… --from --to` fetches a past period day by day. The other commands
   go in Phases 10 and 15.
6. The one DAG, tried on a scratch store. It goes live in Phase 6. Until then the cluster keeps
   the image from before Phase 4. Run `status` from a timer outside Airflow too.
7. The optional `backup` task and `dataviz restore`.

**Exit:** kill tests pass on RustFS and Polaris. One job and four give the same rows. A restored
backup equals the original, and without `[backup]` nothing is copied.

### Phase 6. Migrate and switch

Follow [Migration](#migration). Create namespaces, repositories and the rights of the writer and
reader accounts during deployment. Turn on bucket versioning first. The one DAG starts here. The
six old ones run beside it until a week after the switch, then they are deleted. Only one side
publishes the old pages' week. **Needs your approval** before it writes to the live catalog, and
again before the switch. The originals stay in place, so this test
environment needs no backup first. A production deployment should switch `[backup]` on before it.

After the switch, collect every minute of lightning:

1. Remove `minutes` from both requests in `sources/noaa_glm/source.toml`. Change `sampling` there,
   and the warning on the lightning page, because flashes can then be counted.
2. Raise `max_mb_per_day` from 750 to about 2,500, because a day grows from 0.6 to 1.8 GB.
3. Fetch the missing minutes back to the first collected day, with `run collect:noaa_glm --from`.
   Each past day is about 1.2 GB. NOAA keeps the files in an open bucket.

**Exit:** on seven days, the new layout holds every row of the old one with equal values, and no
source is later than before. `constellation_maintenance` is not needed any more, and its
replacement cannot delete rows. Every hour of lightning has all its files.

### Phase 7. Silver, gold and events

1. `derive` with the six kinds and [monthly gold](#design-rules). Build fire, lightning and
   `silver/weather/reports` first, because storms show it, then the others.
2. The faulty-pixel rule for lightning. One pixel otherwise makes the second and third largest
   storms, and another makes smaller ones. Someone who knows the instrument should review the third
   pixel it found. Set the storm rule on full hours of lightning, because three times the flashes
   change storms and their ids.
3. Convert the six algorithms that give equal results.
4. Events: detectors, runs, ids, members. Then tags, with new hashes, because they contain the
   dataset's name. Publish no event before the names are final.
5. `events/<kind>.toml` replaces `[[events]]` in today's phenomenology files. The old pages read
   those until Phase 15, so leave them in. The panel kind of the same name becomes `timeline`.
6. Move satellite positions to `silver/orbits`.
7. Close the gaps in rules 8 and 13, and refuse scripts that read files.

**Exit:** an updated result equals one built from nothing, for every dataset and kind. Batch,
hourly and random order agree. Reading 30 days of gold takes less than 2 s on RustFS and Polaris,
on a store with a year of partitions.

### Phase 8. Previews

1. The private folder for writes, `dataviz preview`, the plan comment.
2. `release.sh <commit> preview-<n>` and a read-only preview account.
3. Optional, later: registry, release workflow and Argo CD.

**Exit:** two previews run beside production and disappear. A preview that adds a page, a source
and a constellation makes no write request to the shared store.

### Phase 9. Page manifests

1. `ui/components.py` with a signature for every panel kind, then the manifest tables.
2. Write the six manifests over silver and gold.
3. Port the 11 modules that use page names to read them from the declarations.
4. `dataviz new phenomenology`, `constellation` and `source`. The first writes only the page until
   Phase 12 brings notebooks and views.

The hooks that moved weekly publication into each folder are **dropped from this plan**. The old
pages keep `weekly.py` as it is until they go.

**Exit:** a new folder passes `dataviz validate` without an edit under `src/`. Phase 11 draws it.

### Phase 10. Engine in Python

1. `pipeline seed` becomes a task that fills `silver/imports`, so every page has offline data.
2. Settle the format of the data a page receives, the *View*. Then store a sample of it, and write
   the test that compares pages with that sample.
3. The component bodies, `view.build` with the row cap, and an error text per panel, so that one
   panel cannot fail the page.
4. Read through a set of allowed datasets, so an undeclared read is an error.
5. The table that answers from rows or summaries, and one public function in `derive/days.py` that
   says which days are late. Controller and pages both use it. The two prototypes do not fit
   together yet because of it.
6. Measure the lightning page with full hours, and set `rows_up_to` from the result.
7. Fix the errors listed under [Rows and summaries](#rows-and-summaries), and test every filter
   against every panel.

**Exit:** pages match the sample. They equal a plain count of all rows in every window, also for
made-up awkward rows. A cap changes no number. The size budget holds.

### Phase 11. Engine in browser and server, replay player

1. Shared helpers into `assets/core/kernel.js`. One draw function per mark.
2. Routes `/p/<id>/`, `/e/<id>/`, `/api/view/…`, `/api/event/…`, `/api/rows/….csv`, `/assets/p/<id>/`.
3. Both caches, the build limit and the memory limit.
4. The replay player for every event kind, with the hours that were not observed shaded.
5. Folder scripts run in their own scope. Two folders that both defined `layout()` silently ran
   the wrong one.
6. "A new version is running" on open pages.

**Exit:** fire and earthquake render from their manifests without a network. A browser test opens
every panel kind and plays every event kind.

### Phase 12. Notebook API, sharing, Studio, first pages

1. `dv.page`, `dv.follow`, `page.read`, `page.show`, `page.replay`, `dv.events`, `dv.event`, `dv.tag`.
   The last four are in no prototype under these names.
2. The absolute period, `where`, pins, **Share**, and the generated notebook.
3. The Studio provider, the templates, `dataviz new view`.
4. Port **fire** as the template, then weather, earthquake and lightning, each with its
   presentation and bulletin.
5. Extend `validate` to notebooks and views.

**Exit:** old and new pages are compared side by side, and you accept each listed difference. One
link opens the same rows on page, view and notebook.

### Phase 13. Space weather and volcanology

1. Solar disk and volcano terrain become custom panels in their folders.
2. Their Studio views, events and remaining algorithms.
3. `/<slug>/` redirects to `/p/<slug>/`, with a mapping for the saved parameters.

**Exit:** you accept each listed difference from the old pages. Every flare and volcano alert
plays. Every old address with saved parameters opens the same thing on the new page.

### Phase 14. Overview, navigation, Analysis, MarimoHub

1. The overview, with one layer per enabled phenomenology and the player's clock.
2. The directory and the pages `/s/`, `/d/` and `/n/`.
3. Analysis on silver and gold, also for an event.
4. `dataviz new notebook`, the runtime image for MarimoHub, then the one-click address. **Needs
   your approval:** it changes the MarimoHub repository.
5. State of health, calibration, the products panel and `export` read the lake, not the Atlas.

**Exit:** a study goes from a page to MarimoHub and back through a pull request. With the Atlas
moved away, every page and `export` still work, with any set of enabled pages.

### Phase 15. Remove the old path

Delete the old notebooks, `notebooks/studio/`, `atlas/`, `publish/`, `algorithms/`,
`assets/legacy/`, `phenomenologies/*.toml`, the old scripts and commands, the modules in `ui/` that
read the Atlas, and the reading of old dataset names. `legacy/atlas` stays in the store as
read-only history.

**Exit:** a test adds a constellation, source, dataset, event kind, page and Studio view, and
serves them with no edit under `src/`. No documentation page is marked as planned.

## Features that change

| Feature | Plan | Phase |
| --- | --- | --- |
| State of health and calibration | Stays a core page | 1, 14 |
| Storm, flare and volcano replays | Events and the one player | 11 to 13 |
| Lightning clusters | `storm` events, everywhere instead of in four boxes | 7 |
| Products panel | Reads gold | 13, 14 |
| Minimum filter with quartiles | Stays, as a filter | 12 |
| Historic ranges | Any period, since nothing is deleted | 12 |
| `?snapshot=` and `DATAVIZ_SNAPSHOT` | Pins and `as_of` | 12 |
| "Load new data" | Per page instead of per site | 11 |
| `export` of all pages to one file | Stays | 14 |

## Open decisions

None of these blocks Phases 0 to 3.

| Question | Recommendation | Needed by |
| --- | --- | --- |
| Keep raw responses of small feeds that forget? | Yes, 4 to 5 GB a year | Phase 4 |
| Are the replay features listed as lost acceptable? | Yes, add back on request | Phase 13 |
| May scientists tag events without review? | No, by pull request | Phase 7 |
| Who reviews, and from which computer? | You, on this machine, at first. Anyone else needs a cluster they can reach | Phase 8 |
| Must a shared link show the exact version for good? | No: exact for two days, then today's rows with a notice | Phase 12 |
| Publish the documentation on GitHub Pages too? | No, that makes it public | any time |

## Risks

| Risk | Mitigation |
| --- | --- |
| The new storage has not run on the live setup | Phases 4 and 5 test on RustFS and Polaris. Phase 6 runs the old and the new pipeline side by side for a week |
| The disk with the store fails | Accepted for the test environment. Production sets `[backup]` |
| Three times as many flashes make the lightning page slow | Measured again in Phase 10. If needed, 24 hours come from the summaries too |
| Rows and columns that sources leave out today go on being lost until Phase 6 is live | Phases 4 to 6 come before all work on pages. Feeds that can be asked again are fetched later |
| A provider changes its format | Rows go to quarantine, raw responses are kept, `status` fails |
| A rename hides stored rows | Declarations are compared with the stores before each release |
| The code grows before it shrinks | The joined data side has 48 modules and 16,800 lines, instead of 40 and 13,100. Phase 15 is part of the work, not optional |
| The move collides with work in progress | Phase 0 commits it. The script can be run again |
| Studio is experimental | Exact version, one module, and the default page does not need it |
| A release cannot be undone once data has new columns | Add in one release, use in the next. The plan comment lists new columns |

## Out of scope

- Installing `dataviz` as a package, or phenomenologies in a separate project.
- A JavaScript bundler. Iceberg tables. Sharing notebooks outside MarimoHub.
- New phenomenologies and visual redesign.

## Verification

After every phase:

```sh
uv run pytest -q
node --test tests/*.test.cjs                  # from Phase 12, add phenomenologies/*/tests/
uv run ruff check && uv run ruff format --check
uv run marimo check --strict notebooks        # from Phase 12, add the folder notebooks
uv run --locked dataviz validate
uv run dataviz export --output .local/orbital.html
```

Then start `uv run --locked dataviz serve --port 8766`, and open the overview and each page. From
Phase 5, also run the kill test. From Phase 7, compare every derived dataset with one built from
nothing.

## Not checked

- **The new writer, controller and events on RustFS, Polaris and Airflow.** They ran on local
  folders. Their predecessors ran on RustFS, and the DAG was only loaded in Airflow. Only reading
  pages was timed on RustFS, in a separate container.
- **GitHub, the registry, Argo CD and OpenShift.** Workflows and manifests were checked as files.
- **More than about two days of live data.** Larger sizes repeat real rows.
- **Other pages on the new engine.** Only fire and lightning ran on it. An earlier engine also drew
  earthquake and weather.
- **The scientific rules:** faulty pixels, the line that divides the two GOES satellites, and the
  settings of the storm and fire detectors. Someone who knows the instruments should review them.
- **Remote networks, phones, screen readers.**

Designs, prototypes and raw results are in `.local/plan-prototypes/`, which is not in version
control. `v2/spine2` holds the joined data side, `v2/summaries` the pages. Seven other areas have a
`DESIGN.md`. Where a design and this plan differ, this plan is newer.
