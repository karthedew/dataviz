# Lightning as one notebook with several views

## Try the Models interaction today

Run the [standalone example](../notebooks/examples/lightning_models.py) from the
repository root. It uses the bundled sample and the current CI and Marimo packages.

```sh
uv run --locked marimo run notebooks/examples/lightning_models.py
```

Switch **Model** while keeping the default 24-hour interval. Both layers use
the same [continuous hour of GOES-19 flashes](../scripts/observations/STORMS.md)
and the existing [cluster detector](../algorithms/storm_detection/compute.py).
Each choice is relative to Baseline and can be selected in any order.

| Model | Active measurements | Detector input | Events | Visible members / total |
| --- | ---: | --- | ---: | ---: |
| Baseline | 4,246 | All flashes, 25 km | 12 | 2,917 / 2,917 |
| Bright flashes | 2,133 | All flashes, 25 km | 12 | 1,456 / 2,917 |
| Compact clusters | 4,246 | All flashes, 15 km | 8 | 1,819 / 1,819 |
| Bright flash clusters | 2,133 | Bright flashes, 25 km | 4 | 953 / 953 |
| Top 10% clusters | 427 | Top decile, 25 km | 0 | 0 / 0 |

**Bright flashes** changes the measurements alone. The original 12 clusters
still exist, including members below the median. **Compact clusters** changes
only the events relative to Baseline. **Bright flash clusters** changes both
by running the detector on the screened measurements. Each cluster needs at
least 100 flashes. The top decile produces zero qualifying clusters. Switching
to 6h instead shows no coverage because the study hour falls outside that range.

Select a flash in the table to find its cluster. **Inspect all source flashes**
also shows excluded measurements without changing the detector or the histogram.
The notebook keeps the source flash ID through every screen. The index in a
filtered detector input identifies a different row population.

This [standalone demonstration](../notebooks/examples/lightning_models.py)
uses the current CI dashboard and native Marimo widgets. It leaves the
[original weekly notebook](../notebooks/lightning.py) and [registered sample
preview](../phenomenologies/lightning/notebook.py) intact. The weekly flash
sample is intermittent and cannot establish storm membership. The workspace,
grid and linking interfaces below are **proposed**.

## Observations

Keep the weekly notebook's snapshot, refresh control and energy calculation.
Extract the map, layers, records and storm explorer from the current
[`plots.dashboard`](../src/constellation_insights/plots.py) so they can be
composed under the application's existing toolbar. Give **Observations** the
default Studio view. Retain **Briefing** and **Bulletin**.

```text
Lightning     Observations  |  Models  |  Briefing  |  Bulletin        UTC range
┌────────────┬──────────────────────────────────┬─────────────────────────────┐
│ Layers     │ Earth                            │ Model ▾                     │
│            │                                  │ Measurements  |  Events     │
│            │ Flash locations or storm replay  │ Controls, list and detail   │
└────────────┴──────────────────────────────────┴─────────────────────────────┘
│ Flash energy over time                                                      │
├──────────────────────────────────────┬──────────────────────────────────────┤
│ Scientist's plot                     │ CI energy histogram                  │
└──────────────────────────────────────┴──────────────────────────────────────┘
```

Pass the finished objects into the layout. Here `flashes` is the active measurement frame
for the current interval. The map and timeline are reusable CI components.
`my_plot` can be any figure that Marimo can render in a layout. Its plotting
library is a notebook dependency. The app configuration only registers Lightning.

```python
# Cell 1
import constellation_insights as ci
import marimo as mo

# Cell 2, after loading the data
flash = ci.ui.selection("flash", source=flashes, key="flash_id")
table = mo.ui.table(
    flashes[["flash_id", "time", "platform", "energy"]],
    selection="single",
    hidden_columns=["flash_id"],
    format_mapping={"energy": "{:,.3f} fJ"},
)

# Cell 3, after constructing the plots and controls
linked_table = ci.ui.link(table, selection=flash)
observations_view = ci.ui.workspace(
    left=layers,
    main=ci.ui.link(flash_map, selection=flash),
    right=mo.vstack(
        [
            model_picker,
            mo.ui.tabs(
                {
                    "Measurements": mo.vstack([energy_controls, linked_table]),
                    "Events": storm_explorer,
                }
            ),
        ]
    ),
    grid=ci.ui.grid(
        ci.ui.row(ci.ui.link(timeline, selection=flash), height=160),
        ci.ui.row(my_plot, energy_histogram),
    ),
)
```

The same table could be a full-width `ci.ui.row(table, height=360)`. The
[Space Weather layout](../src/constellation_insights/assets/solar-disk.css)
uses the same right slot with `right=mo.vstack([flare_details, flare_catalog])`.
Its top card reserves space for the selected flare and sunspot group. The
catalog below has its own filter and scroll position. Both remain visible.

## What happens when a scientist clicks

The grid handles placement. Interaction depends on the component. The proposed
`ci.ui.link` connects the table, map and timeline to the same flash selection.
It can infer the selection key when column names match. A downstream Marimo cell
can already read the selected rows without any CI adapter.

```python
# Separate cell so selection doesn't recreate the table
selected_ids = table.value["flash_id"].tolist()
selected_flashes = flashes.loc[flashes.flash_id.isin(selected_ids)]
```

- **Select** a flash. Highlight its marker and time automatically in linked
  outputs. A table that can only emit selections can still drive the map.
  Highlighting a table row from the map requires support for incoming selections.
  A static figure can redraw from `selected_ids` or stay unchanged.
- **Brush** a time span. Preview it across linked plots. **Filter** applies it
  to the requested outputs. **Use as application time range** updates the toolbar
  and the default interval for other notebooks in this tab.
- **Clear** a selection. Remove its highlights while keeping the filters and UTC
  range. Keep hover and replay ticks in the browser.

Use source IDs scoped to the snapshot. Sorting, filtering and pagination must
preserve them. The example assigns each flash a key within the fixed
snapshot before slicing the interval. A live reader should expose the producer's durable ID.

## Models

The selector in Observations changes the active results immediately. When a
scientist wants an additional comparison view, add a sibling Studio project at
`views/models/` bound to
`<marimo-output value="models_view"></marimo-output>`. A scientist can start
with a few named functions in cells and move them into `models.py` as they grow.
The notebook resolves only the requested result for a given snapshot and range.

| Choice | How Lightning obtains it | What the view can compare |
| --- | --- | --- |
| All sampled flashes | Existing `atlas.study("lightning")` | Source rows and energy distribution |
| Energy ≥ P90 | Existing notebook quantile applied to the same interval | Retained flash IDs and changed statistics |
| [Three-hour median](../algorithms/lightning_energy/algorithm.toml) | `atlas.derived("lightning_energy", version="1.0.0")` when published | Another series with matching input, time bins, units and coverage |
| Storm detections | A detector or published result on continuous observations | Events and memberships for compatible detector runs |

For the optional comparison view, two illustrative cells compare flash populations.

```python
# Cell A
choices = {
    "All sampled flashes": lambda: flashes,
    "Energy ≥ P90": lambda: flashes.loc[flashes.energy >= flashes.energy.quantile(0.9)],
}
picker = mo.ui.dropdown(list(choices), value="Energy ≥ P90", allow_select_none=False)

# Cell B
candidate = choices[picker.value]()
models_view = ci.ui.grid(
    ci.ui.row(picker, height=72),
    ci.ui.row(summary(flashes), summary(candidate), height=140),
    ci.ui.row(energy_plot(flashes), energy_plot(candidate)),
    ci.ui.row(membership_table(flashes, candidate), height=360),
)
```

Here `summary`, `energy_plot` and `membership_table` are scientist-written
functions. Use shared scales and bin edges for the two plots. Show method,
parameters, input version and coverage. The P90 calculation includes ties.
The intermittent flash sample cannot establish a continuous storm rate.
Three-hour medians identify intervals, so clicking one previews a time span.
They have no individual flash ID.

A comparison can preview a candidate independently. **Use in Observations**
selects that model on the map, including its event input and detector settings.
Keep the source and global UTC range unchanged. A view opened in a new session
can reconstruct the choice from the model ID, parameters and input revision.
