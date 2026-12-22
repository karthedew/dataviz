# Lightning as one notebook with several views

## Open the study

For published observations, [connect as a reader](airflow.md#connect-from-the-host)
and start `ci app`. For the fixed example, run
`CONSTELLATION_INSIGHTS_STORAGE=local uv run ci app` from the repository root.
Choose **Phenomenologies → Lightning** or open
[/p/lightning/](http://127.0.0.1:8766/p/lightning/). The study is one Marimo
notebook with four [Studio views](composition.md#studio-views).

| View | Address | What it shows |
| --- | --- | --- |
| Observations | `/p/lightning/` | Map, model, measurements, events, timeline and flash table |
| Models | `/p/lightning/models/` | Baseline next to one other model, on shared axes |
| Briefing | `/p/lightning/briefing/` | Headline numbers, a linked map and the largest clusters |
| Bulletin | `/p/lightning/bulletin/` | The Briefing, plus method, coverage, source and revision |

The files are in [`notebooks/phenomenologies/lightning/`](../notebooks/phenomenologies/lightning/):
`notebook.py`, the named models in `models.py`, the paired bar charts in `charts.py`, and
one Studio project per view under `views/`. To edit it, run `uv run ci dev lightning`.
The editor shows its own time controls in place of the toolbar. Click **Run** if your
Marimo settings do not run a notebook when it opens.

The [standalone example](../notebooks/examples/lightning_models.py) with the same models
still runs without the application.

```sh
uv run --locked marimo run notebooks/examples/lightning_models.py
```

## The models

The publisher selects regions with uninterrupted GOES GLM observations.
The live study reads these windows from the pinned Icechunk `storms` group.
It skips the four practice cases present in older publications. If there is no
overlap with the selected range, the study says `No coverage in this time range`.
An observed window can also have zero qualifying clusters.

Baseline and Bright flashes can use **Published clusters** when the selection
contains whole study windows from one publication and its stored detector version,
code, inputs and parameters match the [cluster detector](../algorithms/storm_detection/compute.py).
Each published membership refers to its original flash. A partial window, a
selection spanning multiple publications, missing results or a different detector
input or radius leads to a **Notebook calculation**. These comparisons stay in
the notebook and leave published products unchanged.

Each model is relative to Baseline, so the result does not depend on the previous
model. The **offline example** uses a [continuous hour of GOES-19 flashes](../scripts/observations/STORMS.md)
on 15 Dec 2026, 07:00–08:00 UTC. The default 24-hour range includes that hour.

| Model | Active measurements | Detector input | Events | Visible members / total |
| --- | ---: | --- | ---: | ---: |
| Baseline | 4,246 | All flashes, 25 km | 12 | 2,917 / 2,917 |
| Bright flashes | 2,133 | All flashes, 25 km | 12 | 1,456 / 2,917 |
| Compact clusters (15 km) | 4,246 | All flashes, 15 km | 8 | 1,819 / 1,819 |
| Bright flash clusters | 2,133 | Bright flashes, 25 km | 4 | 953 / 953 |
| Top 10% clusters | 427 | Top decile, 25 km | 0 | 0 / 0 |

**Bright flashes** changes the measurements alone. The original 12 clusters
still exist, including members below the median. **Compact clusters** changes
only the events. **Bright flash clusters** changes both by running the detector on
the screened measurements. Each cluster needs at least 100 flashes. The top decile
produces zero qualifying clusters. A range without the study hour, such as **Last 6 hours**,
says `No coverage in this time range`. That is not a count of zero.

One cell resolves the measurements and events of the chosen model together, and
everything shown depends on that one result. The detector results are cached for the
session and range, so returning to a model reuses them. The **Flashes** choice and the
energy filter change only what is shown. They never rerun the detector.

The weekly flash sample on the Overview is a different, intermittent sample. It cannot
establish storm membership, so the study does not use it.

## Observations

```text
Lightning     Observations  |  Models  |  Briefing  |  Bulletin        UTC range
┌───────────────────────────────────────────────┬─────────────────────────────┐
│ 2D map: flashes and storm cells                │ Model ▾                     │
│                                               │ Method and headline numbers │
│                                               │ Measurements  |  Events     │
│                                               │ Display filters / About     │
└───────────────────────────────────────────────┴─────────────────────────────┘
│ Flash energy over time                                                      │
├──────────────────────────────────────┬──────────────────────────────────────┤
│ Flash energy histogram               │ Flashes per minute                   │
├──────────────────────────────────────┴──────────────────────────────────────┤
│ Flash table                                                                 │
└─────────────────────────────────────────────────────────────────────────────┘
```

This is the layout cell of [notebook.py](../notebooks/phenomenologies/lightning/notebook.py).
The other cells build each output. The map is a [`ci.ui.atlas`](composition.md#earth-views)
view with two layers, `flashes` and `storms`. The `ci.ui.study` frame restores the science
heading, spacing and panel style around the workspace. **Display filters** holds the
Flashes and Energy controls. **About these observations** holds the sampling explanation.
Measurements replays the span of observed windows within the chosen application
range. The rate chart leaves gaps between windows. At 60 simulated seconds per
real second, the offline hour takes one minute to replay.

**Events** lists all qualifying clusters in a single Marimo table. Search for a region
or open a column’s **⋯** menu and choose **Filter**. For example, filtering **Members**
to 140–200 leaves four clusters in the baseline hour. **Peak/min** is the largest
number of flashes in a UTC minute. **Median (fJ)** uses all member flashes.
**Visible** appears by default when the model excludes some members. Table filters
only narrow the list. Check a row to replay the cluster and see its details.
Selections made on the map or timeline update the details independently of the
table’s checkbox.

Each new strike has the original expanding outline flash, lasting 1.2 seconds of
playback display time in both the 2D map and 3D globe. Pausing freezes the outline;
changing replay speed does not stretch it. Seeking shows the selected tail without
flashing every historical strike at once.

Strike colors encode **when the strike occurred**, in minutes since the first
strike. The original pale-yellow, orange, rose and violet palette runs from the
first to the last strike; a map legend gives the elapsed-minute scale and the first
strike's UTC time. Colors remain fixed as the cursor moves. Measurements uses the
model's active measurement set to define the scale. A selected event uses all
members of that cluster, including members hidden by display filters. The Energy
filter never shifts the scale or recolors retained points. Opacity still decreases
with playback age within the trailing window.

The reusable layer opts into this rendering with `symbol="flash"`. The notebook
passes `time_scale=(first, last)` so the scale remains fixed when a display filter
hides the first or last strike. Other point symbols keep their existing color and
rendering behavior.

```python
_sidebar = [model, mo.md(method()), headline(), tabs]
if event_list is not None:
    _hidden = "" if tabs.value == "Events" else " hidden"
    _sidebar.append(mo.Html(f"<div{_hidden}>{event_list.text}</div>"))
    _sidebar.append(storm_answer)
_sidebar.extend([_filters, _about])
_workspace = ci.ui.workspace(
    main=ci.ui.link(
        ci.ui.link(flash_map, selection=flash, layer="flashes"),
        selection=storm,
        layer="storms",
    ),
    right=mo.vstack(_sidebar),
    grid=ci.ui.grid(
        ci.ui.row(timeline, height=160),
        ci.ui.row(histogram, per_minute),
        ci.ui.row(flash_table, height=360),
    ),
    share={"model": (model.value, result.version)},
)
observations_view = ci.ui.study(
    "Lightning",
    _workspace,
    subtitle="Flash measurements and storm cells",
    source=source.agency + " · GLM",
    accent="#b29aff",
    icon="zap",
    wide_sidebar=True,
)
```

The two selections are declared once.

```python
flash = ci.ui.selection("flash", source=measured, key="flash_id", version=flash_version)
storm = ci.ui.selection("storm", source=events, key="id", version=result.event_run)
span = ci.ui.interval("span")
```

- `flash` covers every flash in the range, so hiding a flash with a filter or a model
  never drops the choice. Its version is the source revision. It survives a model change.
- `storm` covers the clusters of one detector run. Its version is that run: source
  revision, detector input and radius. **Bright flashes** keeps the Baseline run, and so
  the chosen cluster. **Compact clusters** clears it.
- The Measurements and Events tabs keep their own state in a `mo.state` cell, so a model
  change keeps the open tab.

## What happens when a scientist clicks

- **Select a flash** on the map or in the table. The map highlights it and stops the
  replay. The details name its cluster. Selecting a flash never selects a cluster.
- **Select a cluster** on the map, in the Events table, or at its first flash on a time
  chart. This opens Events, fits the map to that cluster, and replays only its displayed
  members over its own interval. Python measures its members, and the answer shows
  `Updating` until it matches the latest choice. Selecting a cluster never selects a flash.
- **Return to Measurements** to replay all displayed flashes across the study windows.
  The selected cluster stays available. Picking another cluster opens Events again.
- **Select the same record again** to clear it.
- **Brush** a span on the energy timeline to preview it. **Filter** keeps only the flash
  table rows in that span and says how many remain. **Clear filter** restores them.
  **Use as application time range** sets the toolbar range, and the notebook reloads with it.
- **Change the model** in the right panel. The UTC range and open tab stay. A retained
  cluster keeps its camera; a cleared cluster restores the full source extent. Replay
  never starts by itself.

The page address carries the choices as `sel.flash`, `sel.storm` and `sel.model`, each
with its version as `sel.<name>.v`. Copy it to open the same flash, cluster and model in
another tab. A link to a flash or cluster that is no longer in the data says, for example,
`flash 17 isn't available in this data.` and selects nothing. A link made with another
model result says `The model or data has changed since this link was made.` and shows the
current result. After a change of time range, choices that the new range lacks are cleared
without a message.

## Models

The Models view compares Baseline with one other model on the same bins and the same
vertical scale. **Use in Observations** opens Observations with that model.

```python
_values = {"model": (_pair[1].model.id, _pair[1].version)}
if _pair[1].event_run != result.event_run:
    _values["storm"] = None
_apply = ci.ui.open_view("observations", label="Use in Observations", values=_values)
```

A model with another detector run has other clusters, so the button also clears the
chosen cluster. The flash stays. The source and the UTC range do not change.

## Briefing and Bulletin

Both views follow the same model, selections and range. Briefing shows the headline
numbers, a linked map and the five largest clusters. Bulletin adds the method, the study
windows, the source and the revisions of the source, the detector run and the model.
Each Earth view in the notebook has its own `id`, so each keeps its own camera.

## Left out

- Published Lightning results such as the P90 energy screen and the three-hour median
  use the weekly intermittent sample. They are not in the study.
- Separate measurement and event selectors. `ci.ui.shared` and `share=` take any number
  of names, so a scientist can add them. The five named models ship.
